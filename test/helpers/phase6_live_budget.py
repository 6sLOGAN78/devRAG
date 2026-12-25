"""Durable Phase 6 reservations and a test-only, price-capped model relay."""
from __future__ import annotations

import base64
import fcntl
import hmac
import http.client
import json
import os
import secrets
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

MODEL = "openai/gpt-4o-mini"
EMBED_MODEL = "baai/bge-m3"
RESERVATION = 25_000_000  # Billionths of USD, including the full 128K prompt allowance.
EMBED_RESERVATION = 1_000_000  # Eight full 8192-token inputs at $0.012/M.
CEILING = 1_000_000_000
APPROVAL = Path(".planning/phases/06-deep-parsing-and-chunking-breadth/06-30-LIVE-APPROVAL.json")
LEDGER = Path("ragflow-logs/phase6-live-20261220.jsonl")
RETAINED = APPROVAL.with_name("06-30-LIVE-OBSERVED.jsonl")


class BudgetRefused(ValueError):
    pass


def _retain_reservations(path: Path, stream) -> None:
    if path != LEDGER:
        return
    stream.seek(0)
    temporary = RETAINED.with_suffix(".tmp")
    with temporary.open("w") as archive:
        archive.write(stream.read())
        archive.flush()
        os.fsync(archive.fileno())
    temporary.replace(RETAINED)
    directory = os.open(RETAINED.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def reserve(path: Path, kind: str, amount: int, label: str) -> str:
    caps = {"vision": 9, "chat_class": 20, "parser": 8, "embedding": 12}
    if kind not in caps or type(amount) is not int or amount < 0:
        raise BudgetRefused("invalid reservation")
    path.parent.mkdir(exist_ok=True)
    with path.open("a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        rows = [json.loads(line) for line in stream if line.strip()]
        if path == LEDGER and RETAINED.exists():
            retained = [json.loads(line) for line in RETAINED.read_text().splitlines() if line.strip()]
            prefix = min(len(rows), len(retained))
            if rows[:prefix] != retained[:prefix]:
                raise BudgetRefused("local and retained reservations disagree")
            if len(rows) < len(retained):
                for row in retained[len(rows):]:
                    stream.write(json.dumps(row) + "\n")
                rows = retained
                stream.flush()
                os.fsync(stream.fileno())
        reservations = [r for r in rows if r["event"] == "reserve"]
        if sum(r["amount"] for r in reservations) + amount > CEILING or sum(r["kind"] == kind for r in reservations) >= caps[kind]:
            raise BudgetRefused("Phase 6 allowance exhausted")
        request_id = secrets.token_hex(16)
        row = {"event": "reserve", "id": request_id, "kind": kind, "amount": amount, "label": label, "at": datetime.now(UTC).isoformat()}
        stream.write(json.dumps(row) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
        _retain_reservations(path, stream)
    return request_id


def record_result(path: Path, request_id: str, status: int, usage: dict, refusal: str = "") -> None:
    numbers = {k: v for k, v in usage.items() if k in {"prompt_tokens", "completion_tokens", "total_tokens", "cost"} and type(v) in (int, float)}
    with path.open("a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.write(json.dumps({"event": "result", "id": request_id, "status": status, "usage": numbers, "refusal": refusal}) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
        _retain_reservations(path, stream)


def check_approval(approval: dict) -> None:
    model = approval.get("model_candidate", {})
    embedding = approval.get("embedding_candidate", {})
    if (approval.get("status"), approval.get("max_usd"), approval.get("additional_parser_submissions")) != ("approved", 1, 8):
        raise BudgetRefused("Phase 6 approval does not match the live allowance")
    expected_model = {"model": MODEL, "provider": "OpenAI", "context_tokens": 128000, "vision_max_output_tokens": 256,
                      "chat_max_output_tokens": 4096, "chat_class_calls": 20, "vision_calls": 9,
                      "max_prompt_usd_per_million": 0.16, "max_completion_usd_per_million": 0.61,
                      "reserve_usd_per_request": RESERVATION / 1e9}
    expected_embedding = {"model": EMBED_MODEL, "provider": "DeepInfra", "endpoint": "deepinfra/fp32", "context_tokens": 8192,
                          "max_prompt_usd_per_million": 0.012, "reserve_usd_per_request": EMBED_RESERVATION / 1e9,
                          "max_calls": 12, "max_inputs_per_call": 8, "max_total_inputs": 96}
    if any(model.get(key) != value for key, value in expected_model.items()) or any(embedding.get(key) != value for key, value in expected_embedding.items()):
        raise BudgetRefused("Phase 6 model or price settings no longer match the approved packet")


def vision_request(body: dict) -> dict:
    if body.get("model") != MODEL or body.get("stream") or body.get("n", 1) != 1:
        raise BudgetRefused("unsupported vision request")
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 4:
        raise BudgetRefused("invalid messages")
    images = 0
    clean = []
    for message in messages:
        role, content = message.get("role"), message.get("content")
        if role not in ("system", "user"):
            raise BudgetRefused("invalid role")
        if isinstance(content, str) and len(content) <= 8192:
            clean.append({"role": role, "content": content})
            continue
        if role != "user" or not isinstance(content, list) or len(content) != 2:
            raise BudgetRefused("invalid multimodal request")
        parts = []
        for part in content:
            if part.get("type") == "text" and isinstance(part.get("text"), str) and len(part["text"]) <= 8192:
                parts.append({"type": "text", "text": part["text"]})
            elif part.get("type") == "image_url":
                url = part["image_url"]["url"]
                prefix = "data:image/png;base64,"
                if not url.startswith(prefix):
                    raise BudgetRefused("only fixture PNGs supported")
                raw = base64.b64decode(url[len(prefix):], validate=True)
                if len(raw) > 4 * 1024 * 1024 or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise BudgetRefused("invalid image")
                images += 1
                parts.append({"type": "image_url", "image_url": {"url": url}})
            else:
                raise BudgetRefused("invalid content")
        clean.append({"role": role, "content": parts})
    output = body.get("max_completion_tokens", body.get("max_tokens", 256))
    if images != 1 or type(output) is not int or not 1 <= output <= 256:
        raise BudgetRefused("vision limits exceeded")
    return {"model": MODEL, "messages": clean, "temperature": 0, "max_tokens": output,
            "provider": {"only": ["openai"], "allow_fallbacks": False,
                         "max_price": {"prompt": 0.16, "completion": 0.61, "request": 0, "image": 0}}}


def chat_request(body: dict) -> dict:
    if body.get("model") != MODEL or type(body.get("stream", False)) is not bool or body.get("n", 1) != 1:
        raise BudgetRefused("unsupported chat request")
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 8:
        raise BudgetRefused("invalid messages")
    clean = []
    for message in messages:
        role, content = message.get("role"), message.get("content")
        if role not in ("system", "user", "assistant") or not isinstance(content, str) or len(content) > 32_768:
            raise BudgetRefused("invalid text message")
        clean.append({"role": role, "content": content})
    output = body.get("max_completion_tokens", body.get("max_tokens", 4096))
    if type(output) is not int or not 1 <= output <= 4096:
        raise BudgetRefused("chat output limit exceeded")
    forwarded = {"model": MODEL, "messages": clean, "temperature": 0, "max_tokens": output,
                 "provider": {"only": ["openai"], "allow_fallbacks": False,
                              "max_price": {"prompt": 0.16, "completion": 0.61, "request": 0, "image": 0}}}
    if body.get("stream"):
        forwarded.update(stream=True, stream_options={"include_usage": True})
    return forwarded


def embedding_request(body: dict) -> dict:
    if body.get("model") != EMBED_MODEL or body.get("encoding_format", "float") != "float":
        raise BudgetRefused("unsupported embedding request")
    inputs = body.get("input")
    if isinstance(inputs, str):
        inputs = [inputs]
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= 8:
        raise BudgetRefused("embedding batch limit exceeded")
    if any(not isinstance(item, str) or not 1 <= len(item.encode("utf-8")) <= 8192 for item in inputs):
        raise BudgetRefused("embedding input limit exceeded")
    return {"model": EMBED_MODEL, "input": inputs, "encoding_format": "float",
            "provider": {"only": ["deepinfra/fp32"], "allow_fallbacks": False,
                         "max_price": {"prompt": 0.012, "completion": 0, "request": 0, "image": 0}}}


@contextmanager
def model_relay(key: str, bind_host: str, path: Path = LEDGER):
    approval = json.loads(APPROVAL.read_text())
    check_approval(approval)
    relay_token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, status, body):
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except OSError:
                pass

        def forward_stream(self, response, request_id):
            usage = {}
            received = 0
            status = 502
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                while line := response.readline(64 * 1024):
                    received += len(line)
                    if received > 512 * 1024 or len(line) == 64 * 1024:
                        break
                    self.wfile.write(line)
                    self.wfile.flush()
                    if line.startswith(b"data:"):
                        payload = line[5:].strip()
                        if payload == b"[DONE]":
                            self.wfile.write(b"\n")
                            self.wfile.flush()
                            status = 200
                            break
                        data = json.loads(payload)
                        usage = data.get("usage") or usage
                        if data.get("error"):
                            break
            except (OSError, ValueError, http.client.HTTPException):
                pass
            finally:
                record_result(path, request_id, status, usage)
                self.close_connection = True

        def do_POST(self):
            if self.path not in {"/v1/chat/completions", "/v1/embeddings"} or not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + relay_token):
                self.send(403, {"error": {"message": "Phase 6 relay refused"}})
                return
            self.connection.settimeout(15)
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 1 <= length <= 6 * 1024 * 1024:
                    raise BudgetRefused("body size")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise BudgetRefused("invalid request")
                if self.path == "/v1/embeddings":
                    forwarded = embedding_request(body)
                    request_id = reserve(path, "embedding", EMBED_RESERVATION, EMBED_MODEL)
                else:
                    multimodal = any(isinstance(message.get("content"), list) for message in body.get("messages", []))
                    forwarded = vision_request(body) if multimodal else chat_request(body)
                    request_id = reserve(path, "vision" if multimodal else "chat_class", RESERVATION, MODEL)
            except (ValueError, TypeError, AttributeError, KeyError, OSError):
                self.send(400, {"error": {"message": "Phase 6 request or budget refused"}})
                return
            connection = http.client.HTTPSConnection("openrouter.ai", timeout=30)
            try:
                connection.request("POST", "/api" + self.path, body=json.dumps(forwarded),
                                   headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
                response = connection.getresponse()
                if forwarded.get("stream") and response.status == 200:
                    self.forward_stream(response, request_id)
                    return
                data = json.loads(response.read(512 * 1024))
                if not isinstance(data, dict):
                    raise ValueError("provider response is not an object")
                error = data.get("error") or {}
                message = str(error.get("message", "")).lower() if isinstance(error, dict) else ""
                refusal = next((label for label, words in (
                    ("image", ("image", "png")),
                    ("price_or_routing", ("price", "endpoint", "routing", "provider")),
                    ("credit", ("credits", "balance")),
                ) if any(word in message for word in words)), "other" if response.status != 200 else "")
                expected_field = "choices" if self.path == "/v1/chat/completions" else "data"
                valid = response.status == 200 and not error and isinstance(data.get(expected_field), list) and bool(data[expected_field])
                status = response.status if response.status != 200 or valid else 502
                usage = data.get("usage")
                record_result(path, request_id, status, usage if isinstance(usage, dict) else {}, refusal or ("invalid_response" if not valid and response.status == 200 else ""))
                if valid:
                    self.send(200, data)
                else:
                    self.send(status, {"error": {"message": "Model provider refused request"}})
            except (OSError, ValueError, AttributeError, TypeError, http.client.HTTPException):
                record_result(path, request_id, 502, {})
                self.send(502, {"error": {"message": "Model provider unavailable"}})
            finally:
                connection.close()

    server = HTTPServer((bind_host, 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://host.docker.internal:{server.server_port}/v1", relay_token
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
