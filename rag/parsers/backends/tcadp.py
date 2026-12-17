"""Tencent LKEAP ReconstructDocumentSSE with TC3 signing and bounded ZIP results."""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import re
import time
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime
from secrets import token_hex
from urllib.parse import urlsplit

import httpx

from common.net.url_guard import Resolver, UnsafeBaseUrl, validate_base_url
from rag.parsers.backend_registry import BackendEndpoint, BackendUnavailable
from rag.parsers.backends.cloud import RESULT_LIMIT, CloudFailure, CloudRequest, json_object
from rag.parsers.types import ParsedBlock

VERSION = "2024-05-22"
ACTION = "ReconstructDocumentSSE"
_CONTENT_TYPE = "application/json; charset=utf-8"
_AUTH = "TC3-HMAC-SHA256"
_IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _headers(host: str, region: str, identifier: str, secret: str, body: bytes, timestamp: int) -> dict[str, str]:
    day = datetime.fromtimestamp(timestamp, UTC).date().isoformat()
    scope = f"{day}/lkeap/tc3_request"
    signed = "content-type;host;x-tc-action"
    canonical = f"POST\n/\n\ncontent-type:{_CONTENT_TYPE}\nhost:{host}\nx-tc-action:{ACTION.lower()}\n\n{signed}\n{hashlib.sha256(body).hexdigest()}"
    signing_text = f"{_AUTH}\n{timestamp}\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}"
    key = ("TC3" + secret).encode()
    for part in (day, "lkeap", "tc3_request"):
        key = hmac.digest(key, part.encode(), "sha256")
    signature = hmac.digest(key, signing_text.encode(), "sha256").hex()
    return {"Host": host, "Content-Type": _CONTENT_TYPE, "Accept": "text/event-stream", "X-TC-Action": ACTION,
            "X-TC-Version": VERSION, "X-TC-Region": region, "X-TC-Timestamp": str(timestamp),
            "Authorization": f"{_AUTH} Credential={identifier}/{scope}, SignedHeaders={signed}, Signature={signature}"}


def _events(chunks: Iterator[bytes]) -> Iterator[dict]:
    partial = b""
    data: list[bytes] = []
    for chunk in chunks:
        *lines, partial = (partial + chunk).split(b"\n")
        for line in lines:
            line = line.removesuffix(b"\r")
            if not line and data:
                yield json_object(b"\n".join(data))
                data.clear()
            elif line.startswith(b"data:"):
                data.append(line[5:].removeprefix(b" "))
    if partial or data:
        raise BackendUnavailable()


def _result_link(events: Iterator[dict]) -> str:
    task = None
    for event in events:
        value = event.get("Response", event)
        if not isinstance(value, dict):
            raise BackendUnavailable()
        error = value.get("Error")
        if isinstance(error, dict) and str(error.get("Code", "")).startswith(("AuthFailure", "UnauthorizedOperation")):
            raise CloudFailure("backend_forbidden", 502)
        identifier, kind = value.get("TaskId"), value.get("ResponseType")
        if (error is not None or not isinstance(identifier, str) or not _IDENTIFIER.fullmatch(identifier)
                or (task is not None and identifier != task)):
            raise BackendUnavailable()
        task = identifier
        if kind in ("PROGRESS", "1"):
            continue
        url = value.get("DocumentRecognizeResultUrl")
        if (kind not in ("TASK_RSP", "2") or not isinstance(url, str) or value.get("FailedPages", []) != []
                or value.get("FailPageNum", 0) != 0):
            raise BackendUnavailable()
        return url
    raise BackendUnavailable()


def _markdown(result: bytes, marker: str, sizes: dict[int, tuple[float, float]], selected: set[int]) -> list[ParsedBlock]:
    try:
        with zipfile.ZipFile(io.BytesIO(result)) as archive:
            entries = archive.infolist()
            markdown = [entry for entry in entries if not entry.is_dir() and entry.filename.endswith(".md")]
            if len(entries) > 2000 or len(markdown) != 1 or markdown[0].file_size > RESULT_LIMIT:
                raise BackendUnavailable()
            # Read a single archive member into memory. Paths and other members are never extracted.
            with archive.open(markdown[0]) as stream:
                raw = stream.read(RESULT_LIMIT + 1)
            if len(raw) > RESULT_LIMIT:
                raise BackendUnavailable()
            content = raw.decode("utf-8-sig")
    except (zipfile.BadZipFile, ValueError, NotImplementedError, RuntimeError, OSError, EOFError):
        raise BackendUnavailable() from None
    before, *pages = re.split(rf"(?m)^[ \t]*{re.escape(marker)}([0-9]{{1,5}})[ \t]*\r?$", content)
    if before.strip() or len(pages) != 2 * len(sizes):
        raise BackendUnavailable()
    output = []
    for number, (page, text) in enumerate(zip(pages[::2], pages[1::2], strict=True), start=1):
        if int(page) != number or number not in sizes:
            raise BackendUnavailable()
        text = re.sub(r"!\[([^\]\n]*)\]\([^\n)]*\)", r"\1", text).strip()
        if number in selected and text:
            output.append(ParsedBlock(text, "text", (), {number: sizes[number]}))
    return output


def parse(content: bytes, endpoint: BackendEndpoint, sizes: dict[int, tuple[float, float]], selected: set[int],
          *, request: CloudRequest, region: str, identifier: str, transport: httpx.BaseTransport | None = None,
          resolve: Resolver | None = None) -> list[ParsedBlock]:
    if endpoint.version != VERSION or not endpoint.token or not _IDENTIFIER.fullmatch(identifier) or not _IDENTIFIER.fullmatch(region):
        raise CloudFailure("backend_unavailable", 503)
    if len(content) > 6_000_000:
        raise CloudFailure("input_too_large", 413)
    marker = f"DEVRAG_PAGE_{token_hex(12)}_"
    body = json.dumps({"FileType": "PDF", "FileBase64": base64.b64encode(content).decode("ascii"), "Config": {
        "ReturnPageFormat": True, "PageFormat": marker + "{{p}}", "MarkdownImageResponseType": "1",
    }}, separators=(",", ":")).encode()
    host = urlsplit(endpoint.url).netloc
    headers = _headers(host, region, identifier, endpoint.token, body, int(time.time()))
    with httpx.Client(transport=transport, follow_redirects=False, trust_env=False) as client:
        with_stream = request.stream(client, "POST", endpoint.url, limit=1024 * 1024, expected="text/event-stream", headers=headers, content=body)
        try:
            url = _result_link(_events(with_stream))
        finally:
            with_stream.close()
        try:
            target = validate_base_url(url, allow_private=False, resolve=resolve)
            if urlsplit(url).scheme != "https" or not target.host.endswith(".myqcloud.com"):
                raise BackendUnavailable()
        except UnsafeBaseUrl:
            raise BackendUnavailable() from None
    with httpx.Client(transport=transport, follow_redirects=False, trust_env=False) as client:
        response = b"".join(request.stream(client, "GET", url, limit=RESULT_LIMIT))
    return _markdown(response, marker, sizes, selected)
