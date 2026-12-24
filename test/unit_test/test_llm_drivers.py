"""Chat driver contract tests against the loopback fake provider (plan 03-05, LLM-01, LLM-04, LLM-05, LLM-17..20, D-03, D-15).

Ollama and Azure are proven here only (no live key exists for them, D-03). Backoff is injected, so no test waits.
"""
from __future__ import annotations

import asyncio
import gc
import logging
import subprocess
import sys
from pathlib import Path

import pytest

from common.settings import LlmSettings
from rag.llm import resolve_provider
from rag.llm.chat_model import ALLOWED_GEN_CONF_KEYS, Base, LiteLLMBase, _estimate_usage, classify_exception, sanitize_gen_conf
from rag.llm.errors import LLMErrorCode, ModelException
from rag.llm.stream import Usage
from test.helpers.fake_provider import CHAT_PIECES, CHAT_TEXT, FAKE_KEY, SECRET_ECHO_KEY, fake_provider  # noqa: F401  (fixture)
from test.helpers.wait import wait_until

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
HISTORY = [{"role": "user", "content": "hello"}]
EXPECTED_USAGE = Usage(11, 5, 16, False)


class Sleeps:
    """Injected backoff: records the delay and never waits."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


def make(provider, model, base, *, key=FAKE_KEY, version=None, retries=3, timeout=10.0, sleeps=None, allow_private=True) -> LiteLLMBase:
    return LiteLLMBase(
        resolve_provider(provider),
        model,
        key,
        base,
        version,
        llm_settings=LlmSettings(max_retries=retries),
        allow_private=allow_private,
        deny_hosts=(),
        sleep=sleeps if sleeps is not None else Sleeps(),
        timeout=timeout,
    )


def chat_requests(fake, path):
    return [r for r in fake.requests if r.path == path]


# --- generation parameter whitelist (LLM-17, LLM-18) ------------------------------------------------------------
def test_whitelist_is_the_documented_set():
    assert len(ALLOWED_GEN_CONF_KEYS) == 20
    assert {"temperature", "max_completion_tokens", "top_p", "stop", "seed", "tools", "extra_headers", "response_format"} <= ALLOWED_GEN_CONF_KEYS
    assert not {"api_key", "base_url", "api_base", "model", "messages", "mirostat", "model_type", "prompt_type"} & ALLOWED_GEN_CONF_KEYS


def test_sanitize_drops_unknown_keys_and_keeps_known_ones():
    out = sanitize_gen_conf({"temperature": 0.1, "top_p": 0.9, "api_key": "x", "base_url": "http://evil", "mirostat": 2, "model_type": "chat"}, "gpt-4o")
    assert out == {"temperature": 0.1, "top_p": 0.9}


def test_sanitize_keeps_max_tokens_for_ordinary_models_and_handles_none():
    assert sanitize_gen_conf({"max_tokens": 64}, "gpt-4o") == {"max_tokens": 64}
    assert sanitize_gen_conf(None, "gpt-4o") == {}


@pytest.mark.parametrize("model", ["o1", "o3-mini", "o4-mini", "openai/o3-mini"])
def test_sanitize_reasoning_models_drop_temperature_and_move_max_tokens(model):
    out = sanitize_gen_conf({"temperature": 0.3, "max_tokens": 77, "top_p": 1}, model)
    assert "temperature" not in out and "max_tokens" not in out
    assert out["max_completion_tokens"] == 77 and out["top_p"] == 1


def test_sanitize_reasoning_model_keeps_an_explicit_max_completion_tokens():
    assert sanitize_gen_conf({"max_completion_tokens": 5}, "o3-mini") == {"max_completion_tokens": 5}


# --- OpenAI-style providers -------------------------------------------------------------------------------------
async def test_openai_chat_sends_bearer_to_chat_completions_with_a_whitelisted_body(fake_provider):  # noqa: F811
    llm = make("OpenAI", "gpt-4o-mini", fake_provider.base_url)
    conf = {"temperature": 0.2, "max_tokens": 50, "api_key": "leak", "base_url": "http://evil.invalid", "mirostat": 1}
    text, tokens = await llm.async_chat("be brief", HISTORY, conf)
    assert (text, tokens) == (CHAT_TEXT, 16)
    (rec,) = chat_requests(fake_provider, "/v1/chat/completions")
    assert rec.method == "POST" and rec.headers["authorization"] == f"Bearer {FAKE_KEY}"
    assert rec.body["model"] == "gpt-4o-mini"
    assert rec.body["messages"] == [{"role": "system", "content": "be brief"}, *HISTORY]
    assert rec.body["temperature"] == 0.2 and rec.body["max_tokens"] == 50
    assert not {"api_key", "base_url", "mirostat", "api_base"} & set(rec.body)
    assert not rec.body.get("stream")
    assert llm.last_usage == EXPECTED_USAGE


async def test_openrouter_default_base_url_is_public_and_overridable(fake_provider):  # noqa: F811
    default = make("OpenRouter", "meta-llama/llama-3.1-8b-instruct", None)
    assert default.api_base == "https://openrouter.ai/api/v1"
    llm = make("OpenRouter", "meta-llama/llama-3.1-8b-instruct", fake_provider.base_url)
    text, _ = await llm.async_chat("", HISTORY, {})
    assert text == CHAT_TEXT
    (rec,) = chat_requests(fake_provider, "/v1/chat/completions")
    assert rec.headers["authorization"] == f"Bearer {FAKE_KEY}" and rec.body["model"] == "meta-llama/llama-3.1-8b-instruct"
    assert rec.body["messages"] == HISTORY  # an empty system prompt adds no system message


async def test_openai_compatible_works_without_a_key(fake_provider):  # noqa: F811
    llm = make("OpenAI-API-Compatible", "local-model", fake_provider.base_url, key=None)
    text, _ = await llm.async_chat("s", HISTORY, {})
    assert text == CHAT_TEXT
    (rec,) = chat_requests(fake_provider, "/v1/chat/completions")
    assert FAKE_KEY not in rec.headers.get("authorization", "")  # no credential was configured, none is invented


async def test_streaming_yields_only_content_in_order_and_captures_usage(fake_provider):  # noqa: F811
    llm = make("OpenAI", "gpt-4o-mini", fake_provider.base_url)
    pieces = [p async for p in llm.async_chat_streamly("s", HISTORY, {"temperature": 0})]
    assert pieces == list(CHAT_PIECES)
    assert all(isinstance(p, str) and p for p in pieces)
    (rec,) = chat_requests(fake_provider, "/v1/chat/completions")
    assert rec.body["stream"] is True and rec.body["stream_options"] == {"include_usage": True}
    assert llm.last_usage == EXPECTED_USAGE


async def test_usage_is_estimated_when_the_provider_reports_none(fake_provider):  # noqa: F811
    llm = make("OpenAI", "fake-no-usage", fake_provider.base_url)
    pieces = [p async for p in llm.async_chat_streamly("s", HISTORY, {})]
    assert "".join(pieces) == CHAT_TEXT
    assert llm.last_usage is not None and llm.last_usage.total_tokens > 0  # litellm counts a stream that reports none
    text, tokens = await llm.async_chat("s", HISTORY, {})
    assert text == CHAT_TEXT and tokens > 0


def test_estimate_usage_is_marked_estimated_and_counts_both_sides():
    usage = _estimate_usage([{"role": "user", "content": "hello there general"}], "hi back")
    assert usage.estimated is True and usage.prompt_tokens > 0 and usage.completion_tokens > 0
    assert usage.total_tokens == usage.prompt_tokens + usage.completion_tokens


async def test_reasoning_model_gets_max_completion_tokens_and_no_temperature(fake_provider):  # noqa: F811
    llm = make("OpenAI", "o3-mini", fake_provider.base_url)
    await llm.async_chat("s", HISTORY, {"temperature": 0.7, "max_tokens": 321})
    (rec,) = chat_requests(fake_provider, "/v1/chat/completions")
    assert rec.body["max_completion_tokens"] == 321
    assert "temperature" not in rec.body and "max_tokens" not in rec.body


# --- Azure and Ollama (contract only) ---------------------------------------------------------------------------
async def test_azure_uses_the_deployment_path_api_key_header_and_api_version(fake_provider):  # noqa: F811
    llm = make("Azure-OpenAI", "my-deployment", fake_provider.azure_url, version="2024-06-01")
    text, tokens = await llm.async_chat("s", HISTORY, {})
    assert (text, tokens) == (CHAT_TEXT, 16)
    (rec,) = chat_requests(fake_provider, "/openai/deployments/my-deployment/chat/completions")
    assert rec.headers["api-key"] == FAKE_KEY and rec.query["api-version"] == "2024-06-01"
    assert "authorization" not in rec.headers or FAKE_KEY not in rec.headers["authorization"]


async def test_ollama_posts_to_api_chat_without_v1_and_streams(fake_provider):  # noqa: F811
    llm = make("Ollama", "llama3.1", fake_provider.ollama_url, key=None)
    text, tokens = await llm.async_chat("s", HISTORY, {"temperature": 0.1})
    assert text == CHAT_TEXT and tokens == 16
    (rec,) = chat_requests(fake_provider, "/api/chat")
    assert rec.method == "POST" and rec.body["model"] == "llama3.1" and rec.body["messages"][-1]["content"] == "hello"
    assert "authorization" not in rec.headers
    fake_provider.reset()
    pieces = [p async for p in llm.async_chat_streamly("s", HISTORY, {})]
    assert "".join(pieces) == CHAT_TEXT
    assert llm.last_usage == EXPECTED_USAGE
    assert [r.path for r in fake_provider.requests] == ["/api/chat"]


# --- error mapping, retry (LLM-19) ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "model,code,status",
    [
        ("fake-401", LLMErrorCode.ERROR_AUTHENTICATION, 401),
        ("fake-402", LLMErrorCode.ERROR_INVALID_REQUEST, 402),
        ("fake-404", LLMErrorCode.ERROR_INVALID_REQUEST, 404),
        ("fake-filter", LLMErrorCode.ERROR_CONTENT_FILTER, 400),
        ("fake-500", LLMErrorCode.ERROR_SERVER, 500),
    ],
)
async def test_non_retryable_failures_map_and_make_exactly_one_request(fake_provider, model, code, status):  # noqa: F811
    sleeps = Sleeps()
    llm = make("OpenAI", model, fake_provider.base_url, sleeps=sleeps)
    with pytest.raises(ModelException) as info:
        await llm.async_chat("s", HISTORY, {})
    assert info.value.code == code and info.value.provider_status == status and info.value.retryable is False
    assert len(chat_requests(fake_provider, "/v1/chat/completions")) == 1 and sleeps.delays == []


async def test_rate_limit_once_succeeds_after_exactly_one_retry(fake_provider):  # noqa: F811
    sleeps = Sleeps()
    llm = make("OpenAI", "fake-429-once", fake_provider.base_url, sleeps=sleeps)
    text, _ = await llm.async_chat("s", HISTORY, {})
    assert text == CHAT_TEXT
    assert len(chat_requests(fake_provider, "/v1/chat/completions")) == 2
    assert len(sleeps.delays) == 1 and sleeps.delays[0] >= 0.5


async def test_rate_limit_is_retried_a_bounded_number_of_times_then_wrapped(fake_provider):  # noqa: F811
    sleeps = Sleeps()
    llm = make("OpenAI", "fake-429", fake_provider.base_url, retries=2, sleeps=sleeps)
    with pytest.raises(ModelException) as info:
        await llm.async_chat("s", HISTORY, {})
    assert info.value.code == LLMErrorCode.ERROR_MAX_RETRIES and info.value.provider_status == 429
    assert info.value.safe_message == "Rate limit reached."
    assert len(chat_requests(fake_provider, "/v1/chat/completions")) == 3  # one call plus two retries, the SDK adds none
    assert len(sleeps.delays) == 2


async def test_zero_retries_means_one_request(fake_provider):  # noqa: F811
    llm = make("OpenAI", "fake-429", fake_provider.base_url, retries=0)
    with pytest.raises(ModelException) as info:
        await llm.async_chat("s", HISTORY, {})
    assert info.value.code == LLMErrorCode.ERROR_RATE_LIMIT and info.value.retryable
    assert len(chat_requests(fake_provider, "/v1/chat/completions")) == 1


async def test_ollama_failures_map_through_the_same_path(fake_provider):  # noqa: F811
    llm = make("Ollama", "fake-401", fake_provider.ollama_url, key=None)
    with pytest.raises(ModelException) as info:
        await llm.async_chat("s", HISTORY, {})
    assert info.value.code == LLMErrorCode.ERROR_AUTHENTICATION and info.value.safe_message == "Incorrect API key provided."
    assert len(chat_requests(fake_provider, "/api/chat")) == 1


async def test_a_redirect_from_ollama_is_not_followed(fake_provider):  # noqa: F811
    llm = make("Ollama", "fake-redirect", fake_provider.ollama_url, key=None)
    with pytest.raises(ModelException):
        await llm.async_chat("s", HISTORY, {})
    assert fake_provider.hits("/v1/redirect-target") == []


async def test_extra_headers_from_a_caller_are_dropped_unless_the_driver_is_trusted(fake_provider):  # noqa: F811
    conf = {"extra_headers": {"X-Probe": "1"}, "top_p": 0.5}
    await make("OpenAI", "gpt-4o-mini", fake_provider.base_url).async_chat("s", HISTORY, conf)
    assert "x-probe" not in chat_requests(fake_provider, "/v1/chat/completions")[0].headers
    fake_provider.reset()
    trusted = make("OpenAI", "gpt-4o-mini", fake_provider.base_url)
    trusted.trust_extra_headers = True
    await trusted.async_chat("s", HISTORY, conf)
    assert chat_requests(fake_provider, "/v1/chat/completions")[0].headers["x-probe"] == "1"


async def test_a_stream_that_fails_to_open_maps_the_same_way(fake_provider):  # noqa: F811
    llm = make("OpenAI", "fake-401", fake_provider.base_url)
    with pytest.raises(ModelException) as info:
        _ = [p async for p in llm.async_chat_streamly("s", HISTORY, {})]
    assert info.value.code == LLMErrorCode.ERROR_AUTHENTICATION


async def test_a_call_timeout_maps_to_error_timeout(fake_provider):  # noqa: F811
    llm = make("OpenAI-API-Compatible", "anything", fake_provider.slow_url, retries=0, timeout=0.3)
    with pytest.raises(ModelException) as info:
        await llm.async_chat("s", HISTORY, {})
    assert info.value.code == LLMErrorCode.ERROR_TIMEOUT and info.value.retryable


async def test_a_refused_connection_maps_to_error_connection():
    llm = make("OpenAI-API-Compatible", "m", "http://127.0.0.1:9/v1", retries=0)
    with pytest.raises(ModelException) as info:
        await llm.async_chat("s", HISTORY, {})
    assert info.value.code == LLMErrorCode.ERROR_CONNECTION


async def test_a_provider_echoing_the_key_never_reaches_the_message_or_the_log(fake_provider, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    llm = make("OpenAI", "fake-secret-echo", fake_provider.base_url)
    with pytest.raises(ModelException) as info:
        await llm.async_chat("s", HISTORY, {})
    exc = info.value
    assert SECRET_ECHO_KEY not in exc.safe_message and "***" in exc.safe_message
    assert SECRET_ECHO_KEY not in str(exc) and SECRET_ECHO_KEY not in repr(exc)
    assert SECRET_ECHO_KEY not in caplog.text and FAKE_KEY not in caplog.text


# --- SSRF (T-03-05-01) ------------------------------------------------------------------------------------------
async def test_a_redirect_is_not_followed(fake_provider):  # noqa: F811
    llm = make("OpenAI", "fake-redirect", fake_provider.base_url)
    with pytest.raises(ModelException):
        await llm.async_chat("s", HISTORY, {})
    assert fake_provider.hits("/v1/redirect-target") == []
    assert len(chat_requests(fake_provider, "/v1/chat/completions")) == 1


@pytest.mark.parametrize("base", ["http://169.254.169.254/v1", "http://[fd00:ec2::254]/v1", "http://es01:9200/v1", "http://minio:9000"])
async def test_metadata_and_internal_addresses_are_refused_before_any_request(fake_provider, base):  # noqa: F811
    llm = make("OpenAI-API-Compatible", "m", base)
    with pytest.raises(ModelException) as info:
        await llm.async_chat("s", HISTORY, {})
    assert info.value.code == LLMErrorCode.ERROR_INVALID_REQUEST
    assert fake_provider.requests == []


async def test_a_loopback_base_url_is_refused_when_private_addresses_are_not_allowed(fake_provider):  # noqa: F811
    llm = make("OpenAI-API-Compatible", "m", fake_provider.base_url, allow_private=False)
    with pytest.raises(ModelException) as info:
        _ = [p async for p in llm.async_chat_streamly("s", HISTORY, {})]
    assert info.value.code == LLMErrorCode.ERROR_INVALID_REQUEST
    assert fake_provider.requests == []


@pytest.mark.parametrize("streaming", [False, True], ids=["chat", "stream"])
async def test_base_url_dns_lookup_runs_off_the_event_loop(monkeypatch, streaming):
    """Audit R1 M-02: the SSRF guard's getaddrinfo must not block the request loop; refusal semantics are unchanged."""
    import asyncio

    from common.net import url_guard

    on_loop: list[bool] = []

    def resolve(_host, _port):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        raise OSError("lookup failed")

    monkeypatch.setattr(url_guard, "_default_resolve", resolve)
    llm = make("OpenAI-API-Compatible", "m", "http://chat-host.invalid:8000/v1", allow_private=False)
    with pytest.raises(ModelException) as info:
        if streaming:
            _ = [p async for p in llm.async_chat_streamly("s", HISTORY, {})]
        else:
            await llm.async_chat("s", HISTORY, {})
    assert info.value.code == LLMErrorCode.ERROR_INVALID_REQUEST and "unresolvable" in info.value.safe_message
    assert on_loop and not any(on_loop)


class BlockingResolver:
    """Stands in for getaddrinfo: each lookup records its host and blocks until the test releases it."""

    def __init__(self) -> None:
        import threading

        self.release = threading.Event()
        self.hosts: list[str] = []
        self._lock = threading.Lock()

    def __call__(self, host, _port):
        with self._lock:
            self.hosts.append(host)
        if not self.release.wait(timeout=20):
            raise OSError("test resolver was not released")
        return ["93.184.216.34"]  # a public address, so the guard accepts it


@pytest.fixture
def blocking_resolver(monkeypatch):
    from common.net import url_guard

    resolver = BlockingResolver()
    monkeypatch.setattr(url_guard, "_default_resolve", resolver)
    yield resolver
    resolver.release.set()


def _custom(host: str, timeout: float = 30, workspace: str = "") -> LiteLLMBase:
    llm = make("OpenAI-API-Compatible", "m", f"http://{host}:8000/v1", allow_private=False, timeout=timeout)
    llm.workspace = workspace
    return llm


async def test_a_slow_base_url_lookup_times_out_closed(blocking_resolver):
    """Audit R1 M-02: the waiter gives up at min(5 s, call timeout) with the guard's typed refusal; no request is sent."""
    llm = _custom("slow-dns.invalid", timeout=0.3)
    with pytest.raises(ModelException) as info:
        await llm.async_chat("s", HISTORY, {})
    assert info.value.code == LLMErrorCode.ERROR_INVALID_REQUEST and not info.value.retryable
    assert info.value.safe_message == "base URL rejected: unresolvable"
    assert blocking_resolver.hosts == ["slow-dns.invalid"]


async def test_default_hosts_and_ip_literals_proceed_while_the_guard_pool_is_full(blocking_resolver, fake_provider):  # noqa: F811
    import dataclasses

    from rag.llm import chat_model

    workers = chat_model._GUARD_EXECUTOR._max_workers
    held = [asyncio.create_task(_custom(f"h{index}.invalid", workspace=f"t{index}")._checked_target(None)) for index in range(workers)]
    try:
        await asyncio.to_thread(wait_until, lambda: len(blocking_resolver.hosts) == workers, timeout=5, interval=0.01)
        default = make("OpenAI-API-Compatible", "local-model", fake_provider.base_url, key=None)
        default.spec = dataclasses.replace(default.spec, default_base_url=fake_provider.base_url)
        literal = make("OpenAI-API-Compatible", "local-model", fake_provider.base_url, key=None)  # 127.0.0.1, guarded inline
        assert not chat_model._needs_lookup(literal.api_base)
        for llm in (default, literal):
            text, _ = await asyncio.wait_for(llm.async_chat("s", HISTORY, {}), timeout=10)
            assert text == CHAT_TEXT
        assert len(blocking_resolver.hosts) == workers  # neither call queued a lookup
    finally:
        blocking_resolver.release.set()
        results = await asyncio.gather(*held, return_exceptions=True)
    assert all(result is not None and not isinstance(result, BaseException) for result in results)


async def test_concurrent_calls_to_one_custom_host_all_proceed(monkeypatch):
    """Tenants share model hosts: concurrent lookups for one host run side by side and none is refused."""
    import threading

    from common.net import url_guard

    callers = 6
    together = threading.Barrier(callers, timeout=5)  # passes only if all lookups are in flight at once

    def resolve(_host, _port):
        together.wait()
        return ["93.184.216.34"]

    monkeypatch.setattr(url_guard, "_default_resolve", resolve)
    results = await asyncio.gather(*(_custom("shared-model-host.invalid", workspace=f"t{index}")._checked_target(None) for index in range(callers)))
    assert [result.host for result in results] == ["shared-model-host.invalid"] * callers
    assert all(result.addresses == ("93.184.216.34",) for result in results)


# --- interface and lazy import ----------------------------------------------------------------------------------
def test_base_declares_the_four_chat_methods_and_last_usage():
    for name in ("chat", "async_chat", "chat_streamly", "async_chat_streamly"):
        assert callable(getattr(Base, name))
    assert issubclass(LiteLLMBase, Base)


def test_sync_chat_and_streaming_work_outside_an_event_loop(fake_provider):  # noqa: F811
    llm = make("OpenAI", "gpt-4o-mini", fake_provider.base_url)
    assert llm.chat("s", HISTORY, {}) == (CHAT_TEXT, 16)
    assert list(llm.chat_streamly("s", HISTORY, {})) == list(CHAT_PIECES)
    assert llm.last_usage == EXPECTED_USAGE


def test_sync_streaming_and_chat_leak_no_async_generator_when_gc_runs_mid_stream(fake_provider, gc_at_loop_teardown):  # noqa: F811
    llm = make("OpenAI", "gpt-4o-mini", fake_provider.base_url)
    pieces = []
    for piece in llm.chat_streamly("s", HISTORY, {}):
        pieces.append(piece)
        gc.collect()
    assert pieces == list(CHAT_PIECES)
    assert llm.chat("s", HISTORY, {}) == (CHAT_TEXT, 16)
    gc.collect()


@pytest.mark.parametrize("provider", ["OpenAI", "Ollama"])
def test_sync_streaming_early_exit_leaks_nothing_and_the_driver_stays_usable(fake_provider, gc_at_loop_teardown, provider):  # noqa: F811
    """A consumer that stops after the first piece (generator close) must release every stream and the private loop."""
    llm = make(provider, "llama3" if provider == "Ollama" else "gpt-4o-mini", fake_provider.ollama_url if provider == "Ollama" else fake_provider.base_url)
    for _ in range(3):
        stream = llm.chat_streamly("s", HISTORY, {})
        assert next(stream) == CHAT_PIECES[0]
        gc.collect()
        stream.close()
        del stream
        gc.collect()
    assert list(llm.chat_streamly("s", HISTORY, {})) == list(CHAT_PIECES)
    gc.collect()


async def test_sync_chat_inside_a_running_loop_is_refused(fake_provider):  # noqa: F811
    llm = make("OpenAI", "gpt-4o-mini", fake_provider.base_url)
    with pytest.raises(RuntimeError):
        llm.chat("s", HISTORY, {})


def test_classify_exception_wraps_an_unknown_exception_without_its_text():
    exc = classify_exception(ValueError("secret-text-" + FAKE_KEY))
    assert isinstance(exc, ModelException) and exc.code == LLMErrorCode.ERROR_GENERIC and exc.retryable is False
    assert FAKE_KEY not in exc.safe_message and FAKE_KEY not in str(exc)


def test_classify_exception_passes_a_model_exception_through():
    original = ModelException(LLMErrorCode.ERROR_QUOTA)
    assert classify_exception(original) is original


@pytest.mark.parametrize("module", ["rag.llm", "rag.llm.model_meta", "rag.llm.errors", "rag.llm.retry", "rag.llm.stream", "rag.llm.chat_model"])
def test_importing_the_package_does_not_import_litellm(module):
    code = f"import sys, {module}; bad = [m for m in ('litellm', 'openai') if m in sys.modules]; sys.exit(1 if bad else 0)"
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120, check=False)
    assert result.returncode == 0, result.stderr[-500:]


async def test_drivers_without_a_workspace_share_one_limit(blocking_resolver):
    """A driver nobody labelled is still bounded, so a forgotten label cannot open the whole pool."""
    from rag.llm import chat_model

    unlabelled = [asyncio.create_task(_custom(f"u{n}.invalid")._checked_target(None)) for n in range(chat_model._LOOKUPS_PER_WORKSPACE + 2)]
    labelled = _custom("labelled.invalid", workspace="t")
    try:
        await asyncio.to_thread(wait_until, lambda: len(blocking_resolver.hosts) == chat_model._LOOKUPS_PER_WORKSPACE, timeout=5, interval=0.01)
        other = asyncio.create_task(labelled._checked_target(None))
        await asyncio.to_thread(wait_until, lambda: "labelled.invalid" in blocking_resolver.hosts, timeout=2, interval=0.01)
        assert len(blocking_resolver.hosts) == chat_model._LOOKUPS_PER_WORKSPACE + 1
    finally:
        blocking_resolver.release.set()
        await asyncio.gather(*unlabelled, return_exceptions=True)
    await other


@pytest.mark.parametrize("kind", ["chat", "vision"])
def test_a_provider_key_test_counts_against_its_workspace(monkeypatch, kind):
    from types import SimpleNamespace

    from api.db.services import provider_service
    from rag.llm.vision_model import VisionBase

    seen = []
    monkeypatch.setattr(LiteLLMBase, "chat", lambda self, *_a, **_k: seen.append(self.workspace))
    monkeypatch.setattr(VisionBase, "describe", lambda self, *_a, **_k: seen.append(self.workspace))
    monkeypatch.setattr(provider_service.tenant_llm_service, "internal_hosts", lambda _s: ())
    provider_service._test_model(SimpleNamespace(llm=LlmSettings()), "t1", resolve_provider("OpenAI"), provider_service.ModelRequest("m", kind), "k", None, None)
    assert seen == ["t1"]


async def test_one_workspace_cannot_fill_the_lookup_pool(blocking_resolver):
    """Audit R1 M-02: a workspace has a few lookups at a time; the rest of the pool stays free for the others."""
    from rag.llm import chat_model

    greedy = [asyncio.create_task(_custom(f"g{n}.invalid", workspace="greedy")._checked_target(None)) for n in range(chat_model._GUARD_EXECUTOR._max_workers + 4)]
    other = None
    try:
        await asyncio.to_thread(wait_until, lambda: len(blocking_resolver.hosts) == chat_model._LOOKUPS_PER_WORKSPACE, timeout=5, interval=0.01)
        other = asyncio.create_task(_custom("other.invalid", workspace="other")._checked_target(None))
        await asyncio.to_thread(wait_until, lambda: "other.invalid" in blocking_resolver.hosts, timeout=2, interval=0.01)
        assert len([host for host in blocking_resolver.hosts if host != "other.invalid"]) == chat_model._LOOKUPS_PER_WORKSPACE
    finally:
        blocking_resolver.release.set()
        results = await asyncio.gather(*greedy, *([other] if other else []), return_exceptions=True)
    assert all(not isinstance(result, BaseException) for result in results), "waiting lookups run once a slot is free"
    assert chat_model._LOOKUPS == {}


async def test_an_abandoned_lookup_keeps_its_slot_until_its_thread_ends(blocking_resolver):
    from rag.llm import chat_model

    def custom(timeout: float) -> LiteLLMBase:
        llm = _custom("slow.invalid", timeout=timeout)
        llm.workspace = "w"
        return llm

    for _ in range(chat_model._LOOKUPS_PER_WORKSPACE + 2):
        with pytest.raises(ModelException):
            await custom(0.05)._checked_target(None)
    assert len(blocking_resolver.hosts) <= chat_model._LOOKUPS_PER_WORKSPACE
    blocking_resolver.release.set()
    await asyncio.to_thread(wait_until, lambda: not chat_model._LOOKUPS, timeout=5, interval=0.01)
    assert (await custom(5)._checked_target(None)).host == "slow.invalid"
