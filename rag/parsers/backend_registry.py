"""Operator-only optional PDF services and bounded response normalization."""

from __future__ import annotations

import contextlib
import json
import math
import os
import socket
import tempfile
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any
from urllib.parse import urlsplit

import httpx

from rag.parsers.assets import MAX_ASSETS, encode_asset
from rag.parsers.types import CLOUD_PDF_BACKENDS, OPERATOR_PDF_BACKENDS, PageBox, ParsedBlock


class BackendUnavailable(Exception):
    """A selected provider is absent or did not return its declared dialect."""


# httpx timeouts bound each read, not the whole request, so a backend sending one byte per read window never timed out (audit R2
# WR-07). Bodies are requested uncompressed and read with iter_raw(), so the size cap and the total deadline are checked on every
# network read. A read that is already waiting, including the response headers, is ended by ``_Watch`` instead.
TOTAL_DEADLINE_SECONDS = 50.0
_IDENTITY = {"Accept-Encoding": "identity"}


class _Watch:
    """Ends one provider call at its deadline or on Stop by shutting its socket down, which wakes a blocked read."""

    def __init__(self, budget: float, stopped: Event | None) -> None:
        self.deadline = time.monotonic() + budget
        self.stopped = stopped or Event()
        self._finished = Event()
        self._mutex = Lock()
        self._socket: Any = None
        self._ended = False
        self._thread = Thread(target=self._run, name="pdf-backend-deadline", daemon=True)

    def trace(self, name: str, info: dict[str, Any]) -> None:
        """httpcore's trace extension: the only public way to reach the socket before the response headers arrive."""
        if name in {"connection.connect_tcp.complete", "connection.start_tls.complete"}:
            opened = info["return_value"].get_extra_info("socket")
            with self._mutex:
                self._socket = opened
                if self._ended:
                    self._shut()

    def _shut(self) -> None:
        if self._socket is not None:
            with contextlib.suppress(OSError):
                self._socket.shutdown(socket.SHUT_RDWR)

    def _run(self) -> None:
        while not self._finished.wait(0.1):
            if self.stopped.is_set() or time.monotonic() > self.deadline:
                with self._mutex:
                    self._ended = True
                    self._shut()
                return

    def check(self) -> None:
        if self.stopped.is_set():
            raise BackendUnavailable()
        _past(self.deadline)

    def __enter__(self) -> _Watch:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._finished.set()
        self._thread.join()


def _past(deadline: float) -> None:
    if time.monotonic() > deadline:
        raise BackendUnavailable()


def _raw(response: httpx.Response):
    """Body bytes as they arrive from the network; a compressed body (which could expand past the caps) is refused."""
    if response.headers.get("content-encoding", "identity").strip().lower() not in {"", "identity"}:
        raise BackendUnavailable()
    if response.is_stream_consumed:  # an in-memory response httpx already read (never a network stream); identity, so content == raw
        return iter((response.content,))
    return response.iter_raw()


@dataclass(frozen=True)
class BackendEndpoint:
    url: str
    version: str
    token: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        try:
            parsed = urlsplit(self.url)
            valid = (parsed.scheme in {"http", "https"} and bool(parsed.hostname) and parsed.port != 0
                     and not parsed.username and not parsed.password and not parsed.query
                     and not parsed.fragment and parsed.path in {"", "/"})
        except ValueError:
            valid = False
        if not valid or not self.version or len(self.version) > 64 or any(c.isspace() for c in self.version):
            raise ValueError("invalid operator backend endpoint")


def request_json(endpoint: BackendEndpoint, path: str, content: bytes, fields: dict[str, str], *, transport: httpx.BaseTransport | None = None,
                 stopped: Event | None = None, budget: float = TOTAL_DEADLINE_SECONDS) -> dict[str, Any]:
    """Send one PDF, never follow redirects, and cap the complete JSON response."""
    if not content.startswith(b"%PDF-") or len(content) > 100 * 1024 * 1024:
        raise BackendUnavailable()
    headers = {"Accept": "application/json", **_IDENTITY}
    if endpoint.token:
        headers["Authorization"] = f"Bearer {endpoint.token}"
    try:
        with (_Watch(budget, stopped) as watch,
              httpx.Client(base_url=endpoint.url, timeout=min(50, budget), transport=transport, follow_redirects=False, trust_env=False) as client):
            with client.stream("POST", path, headers=headers, files={"files": ("source.pdf", content, "application/pdf")}, data=fields,
                               extensions={"trace": watch.trace}) as response:
                if response.status_code != 200 or "application/json" not in response.headers.get("content-type", ""):
                    raise BackendUnavailable()
                payload = bytearray()
                for chunk in _raw(response):
                    payload.extend(chunk)
                    watch.check()
                    if len(payload) > 32 * 1024 * 1024:
                        raise BackendUnavailable()
        def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            values = dict(pairs)
            if len(values) != len(pairs):
                raise ValueError("duplicate provider JSON key")
            return values

        result = json.loads(payload, object_pairs_hook=unique_pairs)
        if not isinstance(result, dict):
            raise BackendUnavailable()
        return result
    except (httpx.HTTPError, OSError, ValueError, RecursionError):
        raise BackendUnavailable() from None


def request_attachment(endpoint: BackendEndpoint, path: str, content: bytes, fields: dict[str, str], *, transport: httpx.BaseTransport | None = None,
                       stopped: Event | None = None, budget: float = TOTAL_DEADLINE_SECONDS) -> bytes:
    """Accept a bounded ZIP or poll the pinned wrapper's same-origin result."""
    if not content.startswith(b"%PDF-") or len(content) > 100 * 1024 * 1024:
        raise BackendUnavailable()
    headers = {"Accept": "application/zip", **_IDENTITY}
    if endpoint.token:
        headers["Authorization"] = f"Bearer {endpoint.token}"
    try:
        with (_Watch(min(49, budget), stopped) as watch,
              httpx.Client(base_url=endpoint.url, timeout=min(35, budget), transport=transport, follow_redirects=False, trust_env=False) as client):
            deadline, traced = watch.deadline, {"trace": watch.trace}
            with client.stream("POST", path, headers=headers, files={"file": ("source.pdf", content, "application/pdf")}, data=fields,
                               extensions=traced) as response:
                if response.status_code == 200:
                    return _bounded_zip(response, watch)
                if response.status_code != 202 or "application/json" not in response.headers.get("content-type", ""):
                    raise BackendUnavailable()
                pending = _bounded_status(response, fields["request_id"], watch)
            if pending["status"] in {"failed", "canceled", "submission_unknown"}:
                raise BackendUnavailable()
            request_id = fields["request_id"]
            # The wrapper returns absolute status/result links. Construct local paths instead:
            # a provider response must not choose a new origin for the next request.
            status_path = f"/v1/file_parse/{request_id}"
            while time.monotonic() < deadline:
                with client.stream("GET", status_path, headers=headers, extensions=traced, timeout=min(3, max(0.1, deadline - time.monotonic()))) as status:
                    pending = _bounded_status(status, request_id, watch)
                if pending["status"] == "completed":
                    with client.stream("GET", status_path + "/result", headers=headers, extensions=traced,
                                       timeout=min(5, max(0.1, deadline - time.monotonic()))) as result:
                        return _bounded_zip(result, watch)
                if pending["status"] in {"failed", "canceled", "submission_unknown"}:
                    raise BackendUnavailable()
                watch.stopped.wait(min(0.5, max(0, deadline - time.monotonic())))
                watch.check()
            raise BackendUnavailable()
    except (httpx.HTTPError, OSError, ValueError, KeyError, RecursionError):
        raise BackendUnavailable() from None


def _bounded_zip(response: httpx.Response, watch: _Watch) -> bytes:
    if response.status_code != 200 or "application/zip" not in response.headers.get("content-type", ""):
        raise BackendUnavailable()
    payload = bytearray()
    for chunk in _raw(response):
        payload.extend(chunk)
        watch.check()
        if len(payload) > 32 * 1024 * 1024:
            raise BackendUnavailable()
    return bytes(payload)


def _bounded_status(response: httpx.Response, request_id: str, watch: _Watch) -> dict[str, Any]:
    if response.status_code not in {200, 202} or "application/json" not in response.headers.get("content-type", ""):
        raise BackendUnavailable()
    payload = bytearray()
    for chunk in _raw(response):
        payload.extend(chunk)
        watch.check()
        if len(payload) > 4096:
            raise BackendUnavailable()
    value = json.loads(payload)
    if (not isinstance(value, dict) or value.get("request_id") != request_id
            or value.get("status") not in {"prepared", "pending", "running", "completed", "failed", "canceled", "submission_unknown"}):
        raise BackendUnavailable()
    return value


def page_box(page: int, values: tuple[float, float, float, float], page_sizes: dict[int, tuple[float, float]]) -> PageBox:
    if type(page) is not int or page not in page_sizes:
        raise BackendUnavailable()
    width, height = page_sizes[page]
    x0, top, x1, bottom = values
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
        raise BackendUnavailable()
    if not 0 <= x0 < x1 <= width or not 0 <= top < bottom <= height:
        raise BackendUnavailable()
    return PageBox(page, x0, top, x1, bottom)


def wire_result(name: str, blocks: list[ParsedBlock], page_sizes: dict[int, tuple[float, float]], max_text_bytes: int) -> dict[str, Any]:
    if not blocks or len(blocks) > 100000 or sum(len(block.text.encode()) for block in blocks) > max_text_bytes:
        raise BackendUnavailable()
    assets = [asset for block in blocks for asset in block.assets]
    if len(assets) > MAX_ASSETS or sum(len(asset.content) for asset in assets) > 24 * 1024 * 1024:
        raise BackendUnavailable()
    pages_with_text = {box.page for block in blocks if block.text.strip() for box in block.boxes}
    if name == "tcadp":
        pages_with_text = {page for block in blocks if block.text.strip() for page in block.page_sizes}
    wire = []
    for block in blocks:
        item = asdict(replace(block, assets=(), table=None))
        item["assets"], item["table"] = [encode_asset(asset) for asset in block.assets], None
        wire.append(item)
    return {"schema_version": 1, "blocks": wire,
            "report": {"pages_total": len(page_sizes), "pages_without_text": len(page_sizes) - len(pages_with_text),
                       "layout_backend": name, "layout_regions": len([block for block in blocks if block.boxes])}}


def configured_endpoint(name: str) -> BackendEndpoint:
    """Read only process-level operator settings, never document-submitted options."""
    if name not in OPERATOR_PDF_BACKENDS:
        raise BackendUnavailable()
    prefix = f"PDF_BACKEND_{name.upper()}"
    url = os.environ.get(f"{prefix}_URL", "")
    version = os.environ.get(f"{prefix}_VERSION", "")
    if not url or not version:
        raise BackendUnavailable()
    # MinerU 4.1.6 uses a distinct wrapper/ZIP dialect; other 4.x versions are not inferred.
    if name == "mineru" and not (version.startswith(("2.", "3.")) or version == "4.1.6"):
        raise BackendUnavailable()
    try:
        if name in CLOUD_PDF_BACKENDS and (urlsplit(url).scheme != "https" or not os.environ.get(f"{prefix}_TOKEN")):
            raise BackendUnavailable()
        return BackendEndpoint(url, version, os.environ.get(f"{prefix}_TOKEN", ""))
    except ValueError:
        raise BackendUnavailable() from None


def run_selected(name: str, content: bytes, raw_options: dict[str, Any], *, stopped: Event | None = None,
                 deadline: float = 60) -> dict[str, Any]:
    """Called by DeepDoc's single executor; inspect the original PDF for canonical page dimensions."""
    from pydantic import ValidationError

    from deepdoc import pdf
    from deepdoc.model_runtime import NativeError
    from deepdoc.pdf_service import PDFOptions
    from rag.parsers.backends.cloud import CloudFailure, CloudRequest
    from rag.parsers.errors import FileDamaged, FileTooLarge
    from rag.parsers.page_selection import selected_ranges

    if name not in OPERATOR_PDF_BACKENDS or raw_options.get("backend") != name:
        raise NativeError("invalid_options")
    try:
        option_fields = {key: value for key, value in raw_options.items() if key != "backend"}
        ranges = option_fields.pop("ranges", []) if name in CLOUD_PDF_BACKENDS else []
        if not isinstance(ranges, list) or len(ranges) > 128 or any(
            not isinstance(pair, list) or len(pair) != 2 or any(type(page) is not int for page in pair) or not 1 <= pair[0] <= pair[1]
            for pair in ranges
        ):
            raise NativeError("invalid_options")
        options = PDFOptions.model_validate(option_fields)
        if not options.layout or options.end < options.start:
            raise NativeError("invalid_options")
    except ValidationError:
        raise NativeError("invalid_options") from None
    try:
        endpoint = configured_endpoint(name)
    except BackendUnavailable:
        raise NativeError("backend_unavailable", 503) from None
    try:
        with tempfile.TemporaryDirectory(prefix="deepdoc-external-") as folder:
            path = Path(folder) / "source.pdf"
            path.write_bytes(content)
            with pdf.PDFIUM_LOCK:
                document = pdf._open(path)
                try:
                    total = len(document)
                    if total == 0 or total > options.max_pages:
                        raise BackendUnavailable()
                    page_sizes = {}
                    for index in range(total):
                        page = document[index]
                        try:
                            size = page.get_size()
                            if any(type(value) not in (int, float) or not math.isfinite(value) or value <= 0 or value > 14400 for value in size):
                                raise BackendUnavailable()
                            page_sizes[index + 1] = size
                        finally:
                            page.close()
                finally:
                    document.close()
            intervals = selected_ranges(ranges, (max(0, options.start), min(total, options.end)))
            selected = {page for first, end in intervals for page in range(first + 1, end + 1)}
            if not selected:
                raise BackendUnavailable()
            if name == "tcadp":
                from rag.parsers.backends.tcadp import parse

                blocks = parse(content, endpoint, page_sizes, selected, request=CloudRequest(min(50, deadline), stopped),
                               region=os.environ.get("PDF_BACKEND_TCADP_REGION", ""),
                               identifier=os.environ.get("PDF_BACKEND_TCADP_SECRET_ID", ""))
            elif name == "somark":
                from rag.parsers.backends.somark import parse

                blocks = parse(content, endpoint, page_sizes, selected, request=CloudRequest(min(50, deadline), stopped))
            elif name == "docling":
                from rag.parsers.backends.docling import parse

                blocks = parse(content, endpoint, page_sizes, selected, stopped=stopped, budget=min(50, deadline))
            elif name == "opendataloader":
                from rag.parsers.backends.opendataloader import parse

                blocks = parse(content, endpoint, page_sizes, selected, stopped=stopped, budget=min(50, deadline))
            else:
                from rag.parsers.backends.mineru import parse

                blocks = parse(content, endpoint, page_sizes, selected, stopped=stopped, budget=min(50, deadline))
            return wire_result(name, blocks, {page: page_sizes[page] for page in selected}, options.max_text_bytes)
    except FileTooLarge:
        raise NativeError("file_too_large", 413) from None
    except FileDamaged:
        raise NativeError("file_damaged", 400) from None
    except CloudFailure as exc:
        raise NativeError(exc.code, exc.status) from None
    except (BackendUnavailable, OSError, pdf.pdfium.PdfiumError):
        raise NativeError("backend_failure", 502) from None
