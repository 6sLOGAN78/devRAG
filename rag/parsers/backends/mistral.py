"""Mistral OCR dialect: ``POST {base}/v1/ocr`` with a pinned model and one base64 PDF; page markdown in, ``ParsedBlock`` out (plan 06-27).

Mistral returns Markdown per page and no text geometry, so blocks carry the page size but no boxes: nothing is invented. Image data is
never requested (``include_image_base64`` is false) and image references are dropped from the text.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Callable
from typing import Any

import httpx

from rag.llm.ocr_model import OcrBase, OcrResult, malformed
from rag.parsers.types import ParsedBlock

MAX_PAGE_MARKDOWN = 4 * 1024 * 1024
_IMAGE = re.compile(r"^!\[[^\]]*\]\([^)]*\)$")
_HEADING = re.compile(r"^(#{1,6})\s+(.+)$")
_RULE = re.compile(r"^\|?[\s:|-]+\|?$")


def _table_text(rows: list[str]) -> str:
    lines = []
    for row in rows:
        if _RULE.match(row):
            continue
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        lines.append("\t".join(cells))
    return "\n".join(lines)


def split_markdown(markdown: str, page: int, size: tuple[float, float]) -> list[ParsedBlock]:
    """Headings, pipe tables and paragraphs as blocks in reading order."""
    sizes = {page: size}
    blocks: list[ParsedBlock] = []
    paragraph: list[str] = []
    table: list[str] = []

    def flush() -> None:
        if table:
            text = _table_text(table)
            if text.strip():
                blocks.append(ParsedBlock(text, "table", (), sizes, layout_label="Table"))
            table.clear()
        if paragraph:
            blocks.append(ParsedBlock("\n".join(paragraph), "text", (), sizes, layout_label="Text"))
            paragraph.clear()

    for raw in markdown.splitlines():
        line = raw.strip()
        if not line or _IMAGE.match(line):
            flush()
            continue
        heading = _HEADING.match(line)
        if heading:
            flush()
            blocks.append(ParsedBlock(heading.group(2).strip(), "heading", (), sizes, layout_label="Title", heading_level=len(heading.group(1))))
        elif line.startswith("|"):
            if paragraph:
                flush()
            table.append(line)
        else:
            if table:
                flush()
            paragraph.append(line)
    flush()
    return blocks


def normalize(payload: dict[str, Any], page_sizes: dict[int, tuple[float, float]], selected: set[int]) -> OcrResult:
    pages = payload.get("pages")
    if not isinstance(pages, list) or len(pages) != len(selected):
        raise malformed()
    blocks: list[ParsedBlock] = []
    seen: set[int] = set()
    for item in pages:
        index = item.get("index") if isinstance(item, dict) else None
        markdown = item.get("markdown") if isinstance(item, dict) else None
        if type(index) is not int or index + 1 not in selected or index in seen:
            raise malformed()
        if not isinstance(markdown, str) or len(markdown) > MAX_PAGE_MARKDOWN:
            raise malformed()
        seen.add(index)
        blocks.extend(split_markdown(markdown, index + 1, page_sizes[index + 1]))
    usage = payload.get("usage_info")
    billed = usage.get("pages_processed") if isinstance(usage, dict) else None
    return OcrResult(blocks, billed if type(billed) is int and 0 <= billed <= 1_000_000 else len(seen))


class MistralOcr(OcrBase):
    auth_scheme = "Bearer"
    max_document_bytes = 50 * 1024 * 1024

    def _run(self, client: httpx.Client, content: bytes, page_sizes: dict[int, tuple[float, float]], selected: set[int],
             check: Callable[[], None] | None) -> OcrResult:
        if check is not None:
            check()
        body = {
            "model": self.model_name,
            "document": {"type": "document_url", "document_url": "data:application/pdf;base64," + base64.b64encode(content).decode("ascii")},
            "pages": sorted(page - 1 for page in selected),
            "include_image_base64": False,
        }
        payload = self._send_json(client, "POST", f"{self.api_base}/v1/ocr", json_body=body)
        return normalize(payload, page_sizes, selected)
