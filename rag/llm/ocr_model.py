"""OCR model drivers (plan 06-27, PARSE-23, LLM-13; T-06-27-01..03).

``build_ocr(spec, model, key, base_url, ...)`` returns a driver whose ``parse_pdf(content, page_sizes, selected)`` sends one PDF to the
selected provider and returns an ``OcrResult`` of ``ParsedBlock`` values in PDF page units. PaddleOCR and Mistral have distinct drivers
(``rag.parsers.backends.paddleocr`` and ``rag.parsers.backends.mistral``); this module holds what they share.

Safety rules mirror ``rag.llm.rerank_model``:

* Every request is built here with ``follow_redirects=False`` and ``trust_env=False``. A 3xx is a typed failure, never followed.
* The configured address is checked by ``common.net.url_guard`` before the first request; only the provider's exact documented public
  address skips the DNS step. A provider-returned result link is always checked and receives no credential. A private result address
  is permitted only on the same origin as a custom provider when private provider URLs are enabled.
* The paid submit is sent once: there is no automatic retry. Polling reads are bounded by a deadline and a caller-supplied cancel check.
* Failure text comes only from ``ModelException.safe_message`` (provider message, redacted, cut); response bodies and parsed pages are
  never logged, and the key is held only in the private ``_api_key`` attribute.
* A pinned model id is required: a ``latest`` alias or an unbounded name is refused before any request.
"""

from __future__ import annotations

import json
import logging
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Any

import httpx

from common.net.url_guard import Resolver, UnsafeBaseUrl, validate_base_url
from common.settings import LlmSettings
from rag.llm import Provider, ProviderSpec, validate_base_url_shape
from rag.llm.errors import LLMErrorCode, ModelException
from rag.llm.stream import Usage
from rag.parsers.types import ParsedBlock

logger = logging.getLogger(__name__)

MAX_ANSWER_BYTES = 8 * 1024 * 1024
MAX_RESULT_BYTES = 32 * 1024 * 1024
_ERROR_BODY_LIMIT = 65536
DEADLINE_SECONDS = 120.0
POLL_SECONDS = 2.0
REQUEST_TIMEOUT_SECONDS = 30.0
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

# One page, valid PDF, used only by the provider-save probe.
PROBE_PDF = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Root 1 0 R/Size 4>>\n%%EOF\n"
)
PROBE_PAGE_SIZES = {1: (200.0, 200.0)}


@dataclass(frozen=True)
class OcrResult:
    blocks: list[ParsedBlock]
    pages: int  # pages the provider processed (what the usage counter records)


def malformed() -> ModelException:
    return ModelException(LLMErrorCode.ERROR_GENERIC, message="the OCR provider returned an unexpected answer")


def refused(message: str) -> ModelException:
    return ModelException(LLMErrorCode.ERROR_INVALID_REQUEST, message=message)


def status_error(status: int, body: bytes | None, retry_after: float | None) -> ModelException:
    if status in (401, 403):
        return ModelException(LLMErrorCode.ERROR_AUTHENTICATION, provider_status=status, body=body)
    if status == 402:
        return ModelException(LLMErrorCode.ERROR_QUOTA, provider_status=status, body=body)
    if status == 429:
        return ModelException(LLMErrorCode.ERROR_RATE_LIMIT, provider_status=status, retry_after=retry_after, body=body)
    if status == 503:
        return ModelException(LLMErrorCode.ERROR_SERVER, provider_status=status, retry_after=retry_after, body=body)
    if status == 408:
        return ModelException(LLMErrorCode.ERROR_TIMEOUT, provider_status=status, body=body)
    if 400 <= status < 500:
        return ModelException(LLMErrorCode.ERROR_INVALID_REQUEST, provider_status=status, body=body)
    if status >= 500:
        return ModelException(LLMErrorCode.ERROR_SERVER, provider_status=status, body=body)
    return ModelException(LLMErrorCode.ERROR_GENERIC, provider_status=status)  # a 3xx is never followed


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("duplicate provider JSON key")
    return values


def loads(raw: bytes | str) -> Any:
    return json.loads(raw, object_pairs_hook=_unique_pairs)


def _retry_after(value: str | None) -> float | None:
    try:
        seconds = float(value) if value is not None else None
    except ValueError:
        return None
    return seconds if seconds is not None and seconds >= 0 else None


class OcrBase(ABC):
    """Shared transport rules. A subclass sets ``auth_scheme`` and ``max_document_bytes`` and implements ``_run``."""

    auth_scheme = "Bearer"
    max_document_bytes = 50 * 1024 * 1024

    def __init__(
        self,
        provider_spec: ProviderSpec,
        model_name: str,
        api_key: str | None,
        api_base: str | None,
        api_version: str | None = None,
        *,
        llm_settings: LlmSettings,
        allow_private: bool,
        deny_hosts: Collection[str] = (),
        timeout: float | None = None,
        deadline: float | None = None,
        transport: httpx.BaseTransport | None = None,
        resolve: Resolver | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], object] = time.sleep,
    ) -> None:
        del api_version
        self.spec = provider_spec
        self.model_name = model_name
        self._api_key = api_key
        self.api_base = (api_base or provider_spec.default_base_url or "").strip().rstrip("/") or None
        self.llm_settings = llm_settings
        self.allow_private = allow_private
        self.deny_hosts = tuple(deny_hosts)
        self.timeout = float(timeout if timeout is not None else REQUEST_TIMEOUT_SECONDS)
        self.deadline_seconds = float(deadline if deadline is not None else DEADLINE_SECONDS)
        self._transport = transport
        self._resolve = resolve
        self._clock = clock
        self._sleep = sleep
        self.last_usage: Usage | None = None

    def __repr__(self) -> str:
        return f"{type(self).__name__}(provider={self.spec.name!r}, model={self.model_name!r})"

    # ------------------------------------------------------------------ checks

    def _check_model(self) -> None:
        name = self.model_name
        if not isinstance(name, str) or not _MODEL_NAME.match(name) or "latest" in name.lower():
            raise refused("pin an exact OCR model id; a latest alias is not accepted")

    def _guard(self, url: str, *, own_address: bool) -> None:
        """SSRF check. Only the exact documented provider address skips DNS; nothing a provider returns does."""
        if own_address and self.api_base == self.spec.default_base_url:
            return
        allow_private = self.allow_private and own_address
        if self.allow_private and not own_address and self.api_base and self.api_base != self.spec.default_base_url:
            try:
                base, result = httpx.URL(self.api_base), httpx.URL(url)
            except httpx.InvalidURL:
                raise refused("address rejected: host") from None
            allow_private = (base.scheme, base.host, base.port) == (result.scheme, result.host, result.port)
        try:
            validate_base_url(url, allow_private=allow_private, deny_hosts=self.deny_hosts, resolve=self._resolve)
        except UnsafeBaseUrl as unsafe:
            reason = unsafe.reason
        else:
            return
        raise refused(f"address rejected: {reason}")

    def _check_target(self) -> None:
        problem = validate_base_url_shape(self.spec, self.api_base)
        if problem is not None or self.api_base is None:
            raise refused(f"base URL rejected: {problem or 'base_url_required'}")

    def _headers(self) -> dict[str, str]:
        return {"authorization": f"{self.auth_scheme} {self._api_key}"} if self._api_key else {}

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self.timeout, transport=self._transport, follow_redirects=False, trust_env=False)

    def _scrubbed(self, failure: ModelException) -> ModelException:
        """A provider may echo the submitted key in its message; mask it before the exception leaves the driver."""
        if self._api_key:
            failure.safe_message = failure.safe_message.replace(self._api_key, "***")
        return failure

    # ------------------------------------------------------------------ bounded requests

    def _send(self, client: httpx.Client, method: str, url: str, *, own_address: bool = True, limit: int = MAX_ANSWER_BYTES,
              json_body: Any = None, files: Any = None, data: Any = None, authorized: bool = True) -> bytes:
        """One bounded request. Returns the body bytes of a 2xx answer; raises the typed error for anything else."""
        self._guard(url, own_address=own_address)
        failure: ModelException | None = None
        status, retry_after, raw = 0, None, bytearray()
        try:
            with client.stream(method, url, headers=self._headers() if authorized else {}, json=json_body, files=files, data=data) as response:
                status, retry_after = response.status_code, _retry_after(response.headers.get("retry-after"))
                cap = limit if status < 300 else _ERROR_BODY_LIMIT
                for piece in response.iter_bytes():
                    raw += piece
                    if len(raw) > cap:
                        break
        except (TimeoutError, httpx.TimeoutException):
            failure = ModelException(LLMErrorCode.ERROR_TIMEOUT)
        except (httpx.TransportError, OSError):
            failure = ModelException(LLMErrorCode.ERROR_CONNECTION)
        if failure is not None:
            raise failure
        if status >= 300:
            raise status_error(status, bytes(raw[:_ERROR_BODY_LIMIT]), retry_after)
        if len(raw) > limit:
            raise malformed()
        return bytes(raw)

    def _send_json(self, client: httpx.Client, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        body = self._send(client, method, url, **kwargs)
        try:
            value = loads(body)
        except (ValueError, RecursionError):
            value = None
        if not isinstance(value, dict):
            raise malformed()
        return value

    def _wait(self, deadline: float, check: Callable[[], None] | None) -> None:
        """One poll pause. Cancel is checked first; an elapsed deadline is a typed timeout."""
        if check is not None:
            check()
        if self._clock() >= deadline:
            raise ModelException(LLMErrorCode.ERROR_TIMEOUT)
        self._sleep(min(POLL_SECONDS, max(0.0, deadline - self._clock())))

    # ------------------------------------------------------------------ operations

    @abstractmethod
    def _run(self, client: httpx.Client, content: bytes, page_sizes: dict[int, tuple[float, float]], selected: set[int],
             check: Callable[[], None] | None) -> OcrResult: ...

    def parse_pdf(self, content: bytes, page_sizes: dict[int, tuple[float, float]], selected: set[int], *,
                  check: Callable[[], None] | None = None) -> OcrResult:
        self._check_model()
        if (type(content) is not bytes or not content.startswith(b"%PDF-") or len(content) > self.max_document_bytes
                or not page_sizes or not selected or not selected <= set(page_sizes)):
            raise refused("the document cannot be sent to this OCR model")
        self._check_target()
        self.last_usage = None
        try:
            with self._client() as client:
                result = self._run(client, content, page_sizes, selected, check)
        except ModelException as failed:
            raise self._scrubbed(failed) from None
        self.last_usage = Usage(result.pages, 0, result.pages, False)
        logger.info("ocr pages processed", extra={"provider": self.spec.name, "model": self.model_name, "pages": result.pages})
        return result

    def probe(self) -> None:
        """The provider-save test: one tiny real document. Reaching the model with the key is the test; the text is not inspected."""
        self._check_model()
        self._check_target()
        try:
            with self._client() as client:
                self._run(client, PROBE_PDF, PROBE_PAGE_SIZES, {1}, None)
        except ModelException as failed:
            raise self._scrubbed(failed) from None


def build_ocr(
    spec: ProviderSpec,
    model_name: str,
    api_key: str | None,
    api_base: str | None,
    api_version: str | None = None,
    **kwargs: Any,
) -> OcrBase:
    """Pick the driver for ``spec`` (``ValueError`` when the provider has no OCR driver). Construction does no I/O."""
    if spec.name == Provider.MISTRAL:
        from rag.parsers.backends.mistral import MistralOcr

        return MistralOcr(spec, model_name, api_key, api_base, api_version, **kwargs)
    if spec.name == Provider.PADDLEOCR:
        from rag.parsers.backends.paddleocr import PaddleOcr

        return PaddleOcr(spec, model_name, api_key, api_base, api_version, **kwargs)
    raise ValueError("provider has no OCR driver")


__all__ = ["OcrBase", "OcrResult", "build_ocr", "malformed", "refused"]
