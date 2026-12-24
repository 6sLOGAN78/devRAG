"""OpenDataLoader hybrid conversion with source-page provenance."""

from __future__ import annotations

import base64
from dataclasses import replace
from threading import Event
from typing import Any

import httpx

from rag.parsers.assets import MAX_ASSET_BYTES
from rag.parsers.backend_registry import TOTAL_DEADLINE_SECONDS, BackendEndpoint, BackendUnavailable, request_json
from rag.parsers.backends.docling import normalize
from rag.parsers.types import PageBox, ParsedBlock

VERSION = "2.6.0"
_IMAGE_PREFIXES = ("data:image/png;base64,", "data:image/jpeg;base64,")


def parse(content: bytes, endpoint: BackendEndpoint, sizes: dict[int, tuple[float, float]], selected: set[int], *,
          transport: httpx.BaseTransport | None = None,
          stopped: Event | None = None, budget: float = TOTAL_DEADLINE_SECONDS) -> list[ParsedBlock]:
    if endpoint.version != VERSION or not selected or not selected.issubset(sizes):
        raise BackendUnavailable()
    first, last = min(selected), max(selected)
    covered = set(range(first, last + 1))
    payload = request_json(endpoint, "/v1/convert/file", content, {"page_ranges": f"{first}-{last}"}, transport=transport, stopped=stopped, budget=budget)
    try:
        pages = payload["document"]["json_content"]["pages"]
        if not isinstance(pages, dict) or set(pages) != {str(page) for page in covered} or payload.get("failed_pages"):
            raise BackendUnavailable()
    except (KeyError, TypeError):
        raise BackendUnavailable() from None

    def picture(item: dict[str, Any], boxes: tuple[PageBox, ...]) -> ParsedBlock | None:
        from deepdoc.images import normalize_image

        image = item.get("image")
        uri = image.get("uri") if isinstance(image, dict) else None
        if not isinstance(uri, str) or not uri.startswith(_IMAGE_PREFIXES):
            return None
        data = uri.split(",", 1)[1]
        if len(data) > ((MAX_ASSET_BYTES + 2) // 3) * 4:
            raise BackendUnavailable()
        asset = replace(normalize_image(base64.b64decode(data, validate=True)), page=boxes[0].page)
        return ParsedBlock("", "image", boxes, {box.page: sizes[box.page] for box in boxes}, layout_label="Figure", assets=(asset,))

    return normalize(payload, sizes, selected, picture=picture)
