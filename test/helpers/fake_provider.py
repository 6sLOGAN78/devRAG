"""Loopback stand-in for a third-party model provider (plan 03-05, D-03, D-15).

A real Quart app served by Hypercorn on an ephemeral port, in its own thread and event loop. It is not a stub of any
devRag code: it is the *other end* of the wire, so driver tests exercise the real HTTP client. It records every request
(method, path, query, headers, parsed JSON body) and serves OpenAI, Azure and Ollama shaped chat and embedding endpoints plus
scripted failures chosen by the requested model name.

Use the ``fake_provider`` fixture (one fresh server per test) or the ``running_fake_provider`` context manager (module scope).
The stack variants (``fake_provider_stack`` and ``running_stack_fake_provider``) bind 0.0.0.0 on two ephemeral ports that share one
recorder, so a test that drives the dockerised app can hand it ``stack_base_url`` (``host.docker.internal``, dev compose only) and
read what the app sent. They exist for the lifetime of the test only and serve fake answers and fake keys.
Plan 05-01 additions: ``chat_mode`` picks the streamed text (plain, marker, split_marker, gated, error_midstream; a gated stream
holds after its first piece until ``release_chat()``), ``chat_requests()`` returns the bodies of the chat calls, ``POST /rerank``
answers in the TEI shape and ``POST /api/v1/rerank`` in the OpenRouter shape (scores are the share of query words found in the text);
plan 05-05 adds ``/scripted/<name>/rerank`` and ``/scripted/<name>/api/v1/rerank``, where ``<name>`` picks a scripted failure (fake-401, fake-429-once, fake-500, fake-413, ...).
No fixed waits: readiness is polled with ``wait_until``; ``/slow`` and a gated chat stream wait on ``asyncio.Event`` objects that teardown releases.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import re
import socket
import threading
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from hypercorn.asyncio import serve
from hypercorn.config import Config
from quart import Quart, Response, jsonify, request

from test.helpers.wait import wait_until

FAKE_KEY_PART = ("fake", "provider", "key", "0001")
FAKE_KEY = "-".join(FAKE_KEY_PART)
SECRET_ECHO_KEY = "-".join(("sk", "fakeechoedsecretvalue", "0123456789abcdef"))
CHAT_PIECES = ("Hel", "lo ", "from ", "the fake")
CHAT_TEXT = "".join(CHAT_PIECES)
PROMPT_TOKENS = 11
COMPLETION_TOKENS = 5
MARKER_PIECES = ("Answer text ", "##0$$", " more.")
SPLIT_MARKER_PIECES = ("See ", "##", "1$$", " end.")
GATED_FIRST_PIECE = "Start ##2$$ "
GATED_LAST_PIECE = "end."
ERROR_MIDSTREAM_PIECES = ("Par", "tial ")
TEI_MAX_BATCH = 32
CHAT_MODES = ("plain", "marker", "split_marker", "gated", "gated_before_first", "gated_nonstream", "error_midstream", "long")
STACK_HOST = "host.docker.internal"  # how the dev app container reaches the host (extra_hosts in docker-compose.dev.yml)


@dataclass
class Recorded:
    method: str
    path: str
    query: dict[str, str]
    headers: dict[str, str]
    body: Any
    port: int = 0  # the listener that received it (the stack fixture serves two ports into one recorder)


@dataclass
class FakeProvider:
    port: int
    requests: list[Recorded] = field(default_factory=list)
    embedding_dim: int = 8
    shuffle_embeddings: bool = False
    delay_ms: int = 0  # embedding endpoints answer after this many milliseconds (plan 04-11: slows a call so a cancel can land mid-request)
    chat_mode: str = "plain"  # plan 05-01: one of CHAT_MODES, selects the text streamed by /v1/chat/completions
    chat_response: str | None = None
    chat_responses: list[str] = field(default_factory=list)
    vision_caption: str = "A lighthouse with a red roof. Labels show height 52 metres and calibration offset 73 units."
    chat_pieces: tuple[str, ...] | None = None  # browser hostile-text scene: explicit provider output, never product stubbing
    embed_mode: str = "ok"  # plan 04-18: "ok", "refuse" (400), "timeout" (no answer until teardown) or "ratelimit" (429) on the embedding endpoints
    rerank_mode: str = "ok"  # plan 05-05: "fail" makes both rerank endpoints answer 500, so a test can save a model and then break it
    _counters: dict[str, int] = field(default_factory=dict)
    _loop: asyncio.AbstractEventLoop | None = None
    _release: asyncio.Event | None = None
    _chat_gate: asyncio.Event | None = None
    ocr_jobs: dict[str, dict[str, Any]] = field(default_factory=dict)  # plan 06-27: PaddleOCR-shaped jobs by id
    secondary: FakeProvider | None = None  # stack mode only: the second listener, same recorder

    @property
    def root(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def stack_root(self) -> str:
        return f"http://{STACK_HOST}:{self.port}"

    @property
    def stack_base_url(self) -> str:
        return f"{self.stack_root}/v1"

    @property
    def stack_azure_url(self) -> str:
        return self.stack_root

    @property
    def stack_ollama_url(self) -> str:
        return self.stack_root

    @property
    def stack_ollama_url_b(self) -> str:
        assert self.secondary is not None, "stack_ollama_url_b needs the stack fixture"
        return self.secondary.stack_root

    def requests_on(self, port: int) -> list[Recorded]:
        return [r for r in self.requests if r.port == port]

    @property
    def base_url(self) -> str:
        return f"{self.root}/v1"

    @property
    def azure_url(self) -> str:
        return self.root

    @property
    def ollama_url(self) -> str:
        return self.root

    @property
    def slow_url(self) -> str:
        return f"{self.root}/slow/v1"

    def reset(self) -> None:
        self.requests.clear()
        self.chat_responses.clear()
        self._counters.clear()

    def hits(self, path: str) -> list[Recorded]:
        return [r for r in self.requests if r.path == path]

    def release_slow(self) -> None:
        if self._loop is not None and self._release is not None:
            self._loop.call_soon_threadsafe(self._release.set)

    def release_chat(self) -> None:
        """Let a gated chat stream continue. Callable from any thread; teardown calls it too so no stream hangs."""
        if self._loop is not None and self._chat_gate is not None:
            self._loop.call_soon_threadsafe(self._chat_gate.set)

    def hold_chat(self) -> None:
        """Reset the gated stream for another test in a shared provider fixture."""
        if self._loop is not None and self._chat_gate is not None:
            self._loop.call_soon_threadsafe(self._chat_gate.clear)
            wait_until(lambda: not self._chat_gate.is_set(), timeout=5, interval=0.01)

    def chat_requests(self) -> list[Any]:
        """The parsed bodies of every ``POST /v1/chat/completions`` so far, in arrival order (all listeners)."""
        return [r.body for r in self.requests if r.method == "POST" and r.path == "/v1/chat/completions"]

    def _bump(self, key: str) -> int:
        self._counters[key] = self._counters.get(key, 0) + 1
        return self._counters[key]


def _error_body(message: str, code: str | None = None, kind: str = "invalid_request_error") -> dict[str, Any]:
    return {"error": {"message": message, "type": kind, "code": code, "param": None}}


def _scripted_failure(state: FakeProvider, model: str) -> Response | None:
    """The scripted failures, chosen by requested model name. ``None`` means serve a normal answer."""
    headers = {"Retry-After": "0"}
    if model == "fake-401":
        return _json(_error_body("Incorrect API key provided.", "invalid_api_key", "authentication_error"), 401)
    if model == "fake-402":
        return _json(_error_body("Insufficient credits.", "insufficient_quota", "billing_error"), 402)
    if model == "fake-404":
        return _json(_error_body("The model does not exist.", "model_not_found"), 404)
    if model == "fake-429":
        return _json(_error_body("Rate limit reached.", "rate_limit_exceeded", "rate_limit_error"), 429, headers)
    if model == "fake-429-once" and state._bump("429-once") == 1:
        return _json(_error_body("Rate limit reached.", "rate_limit_exceeded", "rate_limit_error"), 429, headers)
    if model == "fake-500":
        return _json(_error_body("The server had an error.", None, "server_error"), 500)
    if model == "fake-filter":
        return _json(_error_body("The response was filtered due to the prompt triggering content management policy.", "content_filter"), 400)
    if model == "fake-secret-echo":
        return _json(_error_body(f"Incorrect API key provided: {SECRET_ECHO_KEY}. You can find your key elsewhere.", "invalid_api_key"), 400)
    return None


def _json(body: dict[str, Any], status: int = 200, headers: dict[str, str] | None = None) -> Response:
    response = jsonify(body)
    response.status_code = status
    for key, value in (headers or {}).items():
        response.headers[key] = value
    return response


def _chat_completion(model: str) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": "chatcmpl-fake",
        "object": "chat.completion",
        "created": 1,
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": CHAT_TEXT}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": PROMPT_TOKENS, "completion_tokens": COMPLETION_TOKENS, "total_tokens": PROMPT_TOKENS + COMPLETION_TOKENS},
    }
    if model == "fake-no-usage":
        del body["usage"]
    return body


def _chat_pieces(mode: str) -> tuple[str, ...]:
    return {"marker": MARKER_PIECES, "split_marker": SPLIT_MARKER_PIECES, "error_midstream": ERROR_MIDSTREAM_PIECES,
            "long": ("0123456789abcdef" * 64,) * 12}.get(mode, CHAT_PIECES)


def _sse(state: FakeProvider, model: str, wants_usage: bool) -> AsyncIterator[bytes]:
    def frame(payload: dict[str, Any]) -> bytes:
        return b"data: " + json.dumps(payload).encode() + b"\n\n"

    base = {"id": "chatcmpl-fake", "object": "chat.completion.chunk", "created": 1, "model": model}

    async def generate() -> AsyncIterator[bytes]:
        yield frame({**base, "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]})
        mode = state.chat_mode

        def content(piece: str) -> bytes:
            return frame({**base, "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]})

        if mode == "gated_before_first":
            assert state._chat_gate is not None
            await state._chat_gate.wait()
            yield content(GATED_FIRST_PIECE)
            yield content(GATED_LAST_PIECE)
        elif mode == "gated":
            assert state._chat_gate is not None
            yield content(GATED_FIRST_PIECE)
            await state._chat_gate.wait()
            yield content(GATED_LAST_PIECE)
        else:
            for piece in state.chat_pieces or _chat_pieces(mode):
                yield content(piece)
            if mode == "error_midstream":
                raise ConnectionAbortedError("fake provider closes the stream without [DONE]")
        yield frame({**base, "choices": []})  # annotation chunk with no choices
        yield frame({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        if wants_usage and model != "fake-no-usage":
            usage = {"prompt_tokens": PROMPT_TOKENS, "completion_tokens": COMPLETION_TOKENS, "total_tokens": PROMPT_TOKENS + COMPLETION_TOKENS}
            yield frame({**base, "choices": [], "usage": usage})
        yield b"data: [DONE]\n\n"

    return generate()


def _embedding_response(state: FakeProvider, model: str, texts: list[str]) -> dict[str, Any]:
    width = 16 if "dim16" in model else state.embedding_dim  # plan 04-19: a model named ...dim16 answers 16 numbers whatever the provider default is
    rows = [{"object": "embedding", "index": i, "embedding": [round((i + 1) / 10 + j / 100, 4) for j in range(width)]} for i, _ in enumerate(texts)]
    if state.shuffle_embeddings:
        rows.reverse()
    tokens = sum(len(t.split()) or 1 for t in texts)
    body: dict[str, Any] = {"object": "list", "data": rows, "model": model, "usage": {"prompt_tokens": tokens, "total_tokens": tokens}}
    if model == "fake-no-usage":
        del body["usage"]
    return body


def _redirect() -> Response:
    response = Response(status=302)
    response.headers["Location"] = "/v1/redirect-target"
    return response


def _inputs(body: Any) -> list[str]:
    value = (body or {}).get("input", [])
    return [value] if isinstance(value, str) else list(value)


def build_app(state: FakeProvider) -> Quart:
    app = Quart("fake-provider")

    @app.before_request
    async def record() -> None:
        # A forced JSON read drains a multipart upload before its route can parse the form (PaddleOCR jobs), so leave those bodies alone.
        multipart = (request.mimetype or "").startswith("multipart/")
        body = None if multipart else await request.get_json(force=True, silent=True)
        state.requests.append(Recorded(request.method, request.path, dict(request.args), {k.lower(): v for k, v in request.headers}, body, state.port))

    @app.get("/health")
    async def health() -> Response:
        return _json({"ok": True})

    async def openai_chat(model_hint: str | None = None) -> Response:
        body = await request.get_json(force=True, silent=True) or {}
        model = model_hint or str(body.get("model", ""))
        failure = _scripted_failure(state, model)
        if failure is not None:
            return failure
        if model == "fake-redirect":
            response = Response(status=302)
            response.headers["Location"] = "/v1/redirect-target"
            return response
        if body.get("stream"):
            usage = bool((body.get("stream_options") or {}).get("include_usage"))
            return Response(_sse(state, model, usage), mimetype="text/event-stream")
        if state.chat_mode == "gated_nonstream":
            assert state._chat_gate is not None
            await state._chat_gate.wait()
        reply = _chat_completion(model)
        if state.chat_responses:
            reply["choices"][0]["message"]["content"] = state.chat_responses.pop(0)
        elif state.chat_response is not None:
            reply["choices"][0]["message"]["content"] = state.chat_response
        if any(isinstance(message.get("content"),list) and any(isinstance(item,dict) and item.get("type")=="image_url" for item in message["content"]) for message in body.get("messages",[])):
            reply["choices"][0]["message"]["content"] = state.vision_caption
        return _json(reply)

    @app.post("/v1/chat/completions")
    async def chat() -> Response:
        return await openai_chat()

    def rerank_score(query: str, text: str) -> float:
        words = re.findall(r"\w+", query.lower())
        if not words:
            return 0.0
        present = set(re.findall(r"\w+", text.lower()))
        return sum(1 for w in words if w in present) / len(words)

    def ranked(query: str, texts: list[str]) -> list[tuple[int, float]]:
        scored = [(i, rerank_score(query, t)) for i, t in enumerate(texts)]
        return sorted(scored, key=lambda pair: (-pair[1], pair[0]))

    def document_text(item: Any) -> str:
        return str(item.get("text", "")) if isinstance(item, dict) else str(item)

    def rerank_failure(name: str) -> Response | None:
        """Scripted rerank failures chosen by the path (``/scripted/<name>/...``): the TEI wire has no model field to select them by."""
        statuses = {"fake-413": 413, "fake-422": 422, "fake-424": 424, "fake-503": 503}
        if name in statuses:
            return _json({"error": "scripted failure", "error_type": "scripted"}, statuses[name])
        if name == "fake-redirect":
            return _redirect()
        if name == "fake-rerank-500":
            return _json({"error": "Inference failed", "error_type": "backend"}, 500)
        return _scripted_failure(state, name)

    async def tei_answer(name: str | None = None) -> Response:
        body = await request.get_json(force=True, silent=True) or {}
        failure = rerank_failure(name) if name else None
        if failure is None and (state.rerank_mode == "fail" or str(body.get("model", request.args.get("model", ""))) == "fake-rerank-500"):
            failure = rerank_failure("fake-rerank-500")
        if failure is not None:
            return failure
        texts = [document_text(t) for t in body.get("texts", [])]
        if len(texts) > TEI_MAX_BATCH:
            return _json({"error": f"batch size {len(texts)} > maximum allowed batch size {TEI_MAX_BATCH}", "error_type": "validation"}, 413)
        return Response(json.dumps([{"index": i, "score": s} for i, s in ranked(str(body.get("query", "")), texts)]), mimetype="application/json")

    async def openrouter_answer(name: str | None = None) -> Response:
        body = await request.get_json(force=True, silent=True) or {}
        failure = rerank_failure(name) if name else None
        if failure is None and (state.rerank_mode == "fail" or str(body.get("model", "")) == "fake-rerank-500"):
            failure = _json({"error": {"message": "Provider returned error", "code": 500}}, 500)
        if failure is not None:
            return failure
        documents = [document_text(d) for d in body.get("documents", [])]
        order = ranked(str(body.get("query", "")), documents)
        top_n = body.get("top_n")
        if isinstance(top_n, int) and top_n > 0:
            order = order[:top_n]
        results = [{"index": i, "relevance_score": s, "document": {"text": documents[i]}} for i, s in order]
        tokens = sum(len(d.split()) or 1 for d in documents)
        return _json({"id": "rerank-fake", "model": str(body.get("model", "")), "results": results, "usage": {"search_units": 1, "total_tokens": tokens}})

    @app.post("/rerank")
    async def tei_rerank() -> Response:
        return await tei_answer()

    @app.post("/api/v1/rerank")
    async def openrouter_rerank() -> Response:
        return await openrouter_answer()

    @app.post("/scripted/<name>/rerank")
    async def scripted_tei_rerank(name: str) -> Response:
        return await tei_answer(name)

    @app.post("/scripted/<name>/api/v1/rerank")
    async def scripted_openrouter_rerank(name: str) -> Response:
        return await openrouter_answer(name)

    # Plan 06-27: PaddleOCR job and Mistral OCR shaped answers. Test-only; the planted text and the 2x pixel canvas are fixed so tests assert exact facts.
    ocr_title, ocr_body = "Lighthouse 52", "Owner 73 keeps the light."

    def pdf_pages(raw: bytes) -> int:
        return max(1, len(re.findall(rb"/Type\s*/Page(?![a-z])", raw)))

    @app.post("/v1/ocr")
    async def mistral_ocr() -> Response:
        body = await request.get_json(force=True, silent=True) or {}
        model = str(body.get("model", ""))
        failure = _scripted_failure(state, model)
        if failure is not None:
            return failure
        wanted = body.get("pages") if isinstance(body.get("pages"), list) else [0]
        pages = []
        for index in wanted:
            markdown = f"# {ocr_title}\n\n{ocr_body}\n\n| Name | Value |\n| --- | --- |\n| Owner | 73 |" if index == 0 else f"Page {index + 1} text"
            pages.append({"index": index, "markdown": markdown, "images": [], "dimensions": {"dpi": 200, "height": 1684, "width": 1190}})
        return _json({"pages": pages, "model": model, "usage_info": {"pages_processed": len(pages), "doc_size_bytes": 1}})

    @app.post("/api/v2/ocr/jobs")
    async def paddle_submit() -> Response:
        form, files = await request.form, await request.files
        model = str(form.get("model", ""))
        failure = _scripted_failure(state, model)
        if failure is not None:
            return failure
        upload = files.get("file")
        raw = upload.read() if upload is not None else b""
        job = f"job-{len(state.ocr_jobs) + 1}"
        state.ocr_jobs[job] = {"model": model, "pages": pdf_pages(raw), "polls": 0}
        return _json({"data": {"jobId": job}})

    @app.get("/api/v2/ocr/jobs/<job>")
    async def paddle_status(job: str) -> Response:
        entry = state.ocr_jobs.get(job)
        if entry is None:
            return _json({"error": {"message": "unknown job"}}, 404)
        entry["polls"] += 1
        if entry["model"] == "fake-ocr-stuck":
            return _json({"data": {"jobId": job, "state": "running", "errorMsg": ""}})
        if entry["model"] == "fake-ocr-failed":
            return _json({"data": {"jobId": job, "state": "failed", "errorMsg": "scripted OCR failure"}})
        if entry["polls"] < 2:
            return _json({"data": {"jobId": job, "state": "running", "errorMsg": ""}})
        return _json({"data": {"jobId": job, "state": "done", "errorMsg": "", "resultUrl": {"jsonUrl": f"{request.host_url}ocr-results/{job}.jsonl"}}})

    @app.get("/ocr-results/<job>.jsonl")
    async def paddle_result(job: str) -> Response:
        entry = state.ocr_jobs.get(job)
        if entry is None:
            return _json({"error": {"message": "unknown job"}}, 404)
        lines = []
        for number in range(entry["pages"]):
            blocks = [{"block_label": "doc_title", "block_content": ocr_title, "block_bbox": [200, 200, 800, 280], "block_order": 1},
                      {"block_label": "text", "block_content": ocr_body, "block_bbox": [200, 320, 1000, 400], "block_order": 2},
                      {"block_label": "table", "block_content": "<table><tr><td>Owner</td><td>73</td></tr></table>", "block_bbox": [200, 440, 800, 600], "block_order": 3}] if number == 0 else [
                      {"block_label": "text", "block_content": f"Page {number + 1} text", "block_bbox": [200, 200, 800, 280], "block_order": 1}]
            lines.append(json.dumps({"result": {"layoutParsingResults": [{"prunedResult": {"width": 1190, "height": 1684, "parsing_res_list": blocks}, "markdown": {"text": "x"}}]}}))
        return Response("\n".join(lines), mimetype="application/jsonl")

    @app.post("/slow/v1/chat/completions")
    async def slow_chat() -> Response:
        assert state._release is not None
        await state._release.wait()
        return await openai_chat()

    @app.get("/slow")
    async def slow() -> Response:
        assert state._release is not None
        await state._release.wait()
        return _json({"ok": True})

    @app.route("/v1/redirect-target", methods=["GET", "POST"])
    async def redirect_target() -> Response:
        return _json({"reached": True})

    @app.get("/redirect")
    async def redirect() -> Response:
        response = Response(status=302)
        response.headers["Location"] = "/v1/redirect-target"
        return response

    @app.post("/v1/embeddings")
    async def embeddings() -> Response:
        body = await request.get_json(force=True, silent=True) or {}
        model = str(body.get("model", ""))
        if state.delay_ms:
            assert state._release is not None
            with contextlib.suppress(TimeoutError):  # answer after the delay, or at once when teardown releases
                await asyncio.wait_for(state._release.wait(), state.delay_ms / 1000)
        if model == "fake-timeout" or state.embed_mode == "timeout":
            assert state._release is not None
            await state._release.wait()
        if state.embed_mode == "refuse":
            return _json(_error_body("The embedding request was refused.", "invalid_request"), 400)
        if state.embed_mode == "ratelimit":
            return _json(_error_body("Rate limit reached.", "rate_limit_exceeded", "rate_limit_error"), 429, {"Retry-After": "0"})
        failure = _scripted_failure(state, model)
        if model == "fake-redirect":
            return _redirect()
        return failure if failure is not None else _json(_embedding_response(state, model, _inputs(body)))

    def azure_guard() -> Response | None:
        if "api-key" not in request.headers or "api-version" not in request.args:
            return _json(_error_body("Missing api-key header or api-version query.", "missing"), 401)
        return None

    @app.post("/openai/deployments/<deployment>/chat/completions")
    async def azure_chat(deployment: str) -> Response:
        return azure_guard() or await openai_chat(deployment)

    @app.post("/openai/deployments/<deployment>/embeddings")
    async def azure_embeddings(deployment: str) -> Response:
        denied = azure_guard()
        if denied is not None:
            return denied
        body = await request.get_json(force=True, silent=True) or {}
        failure = _scripted_failure(state, deployment)
        return failure if failure is not None else _json(_embedding_response(state, deployment, _inputs(body)))

    @app.post("/api/chat")
    async def ollama_chat() -> Response:
        body = await request.get_json(force=True, silent=True) or {}
        model = str(body.get("model", ""))
        failure = _scripted_failure(state, model)
        if failure is not None:
            return failure
        if model == "fake-redirect":
            response = Response(status=302)
            response.headers["Location"] = "/v1/redirect-target"
            return response
        counts = {"prompt_eval_count": PROMPT_TOKENS, "eval_count": COMPLETION_TOKENS}
        if body.get("stream", True):

            async def lines() -> AsyncIterator[bytes]:
                for piece in CHAT_PIECES:
                    yield json.dumps({"model": model, "message": {"role": "assistant", "content": piece}, "done": False}).encode() + b"\n"
                yield json.dumps({"model": model, "message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop", **counts}).encode() + b"\n"

            return Response(lines(), mimetype="application/x-ndjson")
        return _json({"model": model, "created_at": "2026-01-01T00:00:00Z", "message": {"role": "assistant", "content": CHAT_TEXT}, "done": True, "done_reason": "stop", **counts})

    @app.post("/api/embed")
    async def ollama_embed() -> Response:
        body = await request.get_json(force=True, silent=True) or {}
        model = str(body.get("model", ""))
        failure = _scripted_failure(state, model)
        if failure is not None:
            return failure
        if model == "fake-redirect":
            return _redirect()
        texts = _inputs(body)
        vectors = [[round((i + 1) / 10 + j / 100, 4) for j in range(state.embedding_dim)] for i, _ in enumerate(texts)]
        counts = {} if model == "fake-no-usage" else {"prompt_eval_count": sum(len(t.split()) or 1 for t in texts)}
        return _json({"model": model, "embeddings": vectors, **counts})

    return app


def _serve_in_thread(state: FakeProvider, sock: socket.socket, ready: threading.Event, stop_box: list[Any]) -> None:
    async def main() -> None:
        loop = asyncio.get_running_loop()
        state._loop = loop
        state._release = asyncio.Event()
        state._chat_gate = asyncio.Event()
        stop = asyncio.Event()
        stop_box.extend([loop, stop])
        config = Config()
        config.bind = [f"fd://{sock.fileno()}"]
        config.accesslog = None
        config.errorlog = None
        config.graceful_timeout = 2.0
        ready.set()
        await serve(build_app(state), config, shutdown_trigger=stop.wait)

    asyncio.run(main())


@contextlib.contextmanager
def _serving(bind_host: str, shared: FakeProvider | None = None) -> Iterator[FakeProvider]:
    """One listener. ``shared`` makes it record into another listener's request list and counters."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((bind_host, 0))
    sock.listen(64)
    port = sock.getsockname()[1]
    state = FakeProvider(port=port) if shared is None else FakeProvider(port=port, requests=shared.requests, chat_responses=shared.chat_responses, _counters=shared._counters)
    ready = threading.Event()
    stop_box: list[Any] = []
    thread = threading.Thread(target=_serve_in_thread, args=(state, sock, ready, stop_box), daemon=True, name="fake-provider")
    thread.start()
    try:
        assert ready.wait(10), "fake provider thread did not start"

        def up() -> bool:
            try:
                return httpx.get(f"{state.root}/health", timeout=2.0).status_code == 200
            except httpx.HTTPError:
                return False

        wait_until(up, timeout=15, interval=0.05)
        state.reset()
        yield state
    finally:
        state.release_slow()
        state.release_chat()
        if stop_box:
            loop, stop = stop_box
            loop.call_soon_threadsafe(stop.set)
        thread.join(10)
        with contextlib.suppress(OSError):  # Hypercorn closes the inherited descriptor itself on shutdown
            sock.close()


@contextlib.contextmanager
def running_fake_provider() -> Iterator[FakeProvider]:
    with _serving("127.0.0.1") as state:
        yield state


@contextlib.contextmanager
def running_stack_fake_provider() -> Iterator[FakeProvider]:
    """Two listeners on every interface (the dockerised app reaches the host through it), one shared recorder.

    Test-only: ephemeral ports, fake answers, closed when the context ends (plan 03-12, T-03-12-08).
    """
    with _serving("0.0.0.0") as primary, _serving("0.0.0.0", shared=primary) as secondary:  # noqa: S104
        primary.secondary = secondary
        primary.reset()
        yield primary


@pytest.fixture
def fake_provider() -> Iterator[FakeProvider]:
    with running_fake_provider() as provider:
        yield provider


@pytest.fixture
def fake_provider_stack() -> Iterator[FakeProvider]:
    with running_stack_fake_provider() as provider:
        yield provider
