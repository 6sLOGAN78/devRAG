"""SoMark API v1: submit once, then query the same service for structured pages."""

from __future__ import annotations

import json
import math
import re
from html import unescape
from typing import Any

import httpx

from rag.parsers.backend_registry import BackendEndpoint, BackendUnavailable, page_box
from rag.parsers.backends.cloud import RESULT_LIMIT, CloudFailure, CloudRequest, json_object
from rag.parsers.types import ParsedBlock

VERSION = "v1"
_TASK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_LABELS = {
    "title": ("heading", "Title"), "text": ("text", "Text"), "table": ("table", "Table"),
    "figure": ("text", "Figure"), "figure_caption": ("text", "Figure caption"),
    "table_caption": ("text", "Table caption"), "header": ("text", "Header"), "footer": ("text", "Footer"),
    "reference": ("text", "Reference"), "equation": ("text", "Equation"), "code": ("code", "Text"),
}
_PLAIN_TYPES = {"footnote", "sider", "cate", "cate_item", "choice", "blank", "qrcode", "stamp", "cs", "ce"}


def _number(value: Any) -> bool:
    return type(value) in (int, float) and -1e8 < value < 1e8 and math.isfinite(value)


def _pages(state: dict[str, Any], sizes: dict[int, tuple[float, float]], selected: set[int]) -> list[ParsedBlock]:
    try:
        pages = state["result"]["outputs"]["json"]["pages"]
    except (TypeError, KeyError):
        raise BackendUnavailable() from None
    if not isinstance(pages, list) or len(pages) != len(sizes):
        raise BackendUnavailable()
    by_page: dict[int, list[ParsedBlock]] = {}
    for raw in pages:
        if not isinstance(raw, dict) or type(raw.get("page_num")) is not int:
            raise BackendUnavailable()
        page = raw["page_num"] + 1
        dims, items = raw.get("page_size"), raw.get("blocks")
        if page not in sizes or page in by_page or not isinstance(dims, dict) or not isinstance(items, list) or len(items) > 100000:
            raise BackendUnavailable()
        width, height = dims.get("w"), dims.get("h")
        if not all(_number(v) and v > 0 for v in (width, height)):
            raise BackendUnavailable()
        sx, sy = sizes[page][0] / width, sizes[page][1] / height
        blocks = by_page[page] = []
        for item in items:
            if not isinstance(item, dict):
                raise BackendUnavailable()
            name, rect, text = item.get("type"), item.get("bbox"), item.get("content")
            if not isinstance(name, str) or name not in (_LABELS.keys() | _PLAIN_TYPES) or not isinstance(text, str):
                raise BackendUnavailable()
            if not isinstance(rect, list) or len(rect) != 4 or not all(_number(v) for v in rect):
                raise BackendUnavailable()
            x0, top, x1, bottom = rect
            box = page_box(page, (x0 * sx, top * sy, x1 * sx, bottom * sy), sizes)
            level = item.get("title_level", 1) if name == "title" else 0
            if type(level) is not int or not 0 <= level <= 6 or (name == "title" and level == 0):
                raise BackendUnavailable()
            if page not in selected or item.get("display") is False:
                continue
            kind, label = _LABELS.get(name, ("text", "Text"))
            text = re.sub(r"!?\[([^\]\n]*)\]\([^\n)]*\)", r"\1", text)
            if item.get("format") in ("html", "chart-html"):
                text = re.sub(r"</t[dh]>", "\t", text, flags=re.IGNORECASE)
                text = re.sub(r"</tr>", "\n", text, flags=re.IGNORECASE)
                text = unescape(re.sub(r"<[^>]+>", "", text))
            if text.strip() and item.get("format") not in ("url", "image", "base64"):
                blocks.append(ParsedBlock(text.strip(), kind, (box,), {page: sizes[page]}, layout_label=label, heading_level=level))
    return [block for page in sorted(selected) for block in by_page[page]]


def parse(content: bytes, endpoint: BackendEndpoint, sizes: dict[int, tuple[float, float]], selected: set[int],
          *, request: CloudRequest, transport: httpx.BaseTransport | None = None) -> list[ParsedBlock]:
    if endpoint.version != VERSION or not endpoint.token:
        raise CloudFailure("backend_unavailable", 503)
    if len(sizes) > 300:
        raise CloudFailure("input_too_large", 413)
    base = endpoint.url.rstrip("/") + "/api/v1/parse"

    def post(client: httpx.Client, path: str, **kwargs: Any) -> dict[str, Any]:
        body = json_object(b"".join(request.stream(client, "POST", base + path, limit=RESULT_LIMIT, expected="application/json", **kwargs)))
        code = body.get("code")
        if code == 1107:
            raise CloudFailure("backend_forbidden", 502)
        if code == 1102:
            raise CloudFailure("backend_timeout", 504)
        if type(code) is not int or code != 0 or not isinstance(body.get("data"), dict):
            raise BackendUnavailable()
        return body["data"]

    with httpx.Client(transport=transport, follow_redirects=False, trust_env=False) as client:
        submitted = post(client, "/async", files={"file": ("source.pdf", content, "application/pdf")}, data={
            "api_key": endpoint.token, "output_formats": "json",
            "feature_config": json.dumps({"enable_text_cross_page": False, "enable_table_cross_page": False,
                                          "enable_inline_image": False, "enable_table_image": False}),
        })
        task = submitted.get("task_id")
        if not isinstance(task, str) or not _TASK.fullmatch(task):
            raise BackendUnavailable()
        while True:
            state = post(client, "/async_check", files={"task_id": (None, task), "api_key": (None, endpoint.token)})
            if state.get("task_id") != task:
                raise BackendUnavailable()
            status = state.get("status")
            if status == "success":
                return _pages(state, sizes, selected)
            if status not in ("pending", "processing", "running", "queued"):
                raise BackendUnavailable()
            request.wait()
