"""PaddleOCR job dialect: submit ``/api/v2/ocr/jobs``, poll the job, read the JSON-lines result (plan 06-27).

One multipart submit per document (never retried). The status route is built locally from the job id; the result link comes from the
provider, so it is checked by the same URL guard as any address, is fetched without the credential and without redirects. Page boxes are
image pixels and are scaled to PDF points with the page's own pixel size; an unknown block label, a bad box or a result that does not
cover every page is refused rather than repaired.
"""

from __future__ import annotations

import html
import math
import re
from collections.abc import Callable
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote

import httpx

from rag.llm.errors import LLMErrorCode, ModelException
from rag.llm.ocr_model import MAX_RESULT_BYTES, OcrBase, OcrResult, loads, malformed, refused
from rag.parsers.backend_registry import BackendUnavailable, page_box
from rag.parsers.types import ParsedBlock

_JOB_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
_PX_TOLERANCE = 2.0  # points a scaled box may overshoot the page before it is refused

# label -> (block kind, layout label, heading level, keeps text)
_LABELS: dict[str, tuple[str, str | None, int, bool]] = {
    "text": ("text", "Text", 0, True),
    "content": ("text", "Text", 0, True),
    "abstract": ("text", "Text", 0, True),
    "aside_text": ("text", "Text", 0, True),
    "footnote": ("text", "Text", 0, True),
    "vertical_text": ("text", "Text", 0, True),
    "doc_title": ("heading", "Title", 1, True),
    "paragraph_title": ("heading", "Title", 2, True),
    "table": ("table", "Table", 0, True),
    "table_title": ("text", "Table caption", 0, True),
    "figure_title": ("text", "Figure caption", 0, True),
    "chart_title": ("text", "Figure caption", 0, True),
    "header": ("text", "Header", 0, True),
    "footer": ("text", "Footer", 0, True),
    "number": ("text", "Footer", 0, True),
    "formula": ("text", "Equation", 0, True),
    "formula_number": ("text", "Equation", 0, True),
    "reference": ("text", "Reference", 0, True),
    "algorithm": ("code", "Text", 0, True),
    # Regions whose pixels are never fetched here: their text, if any, is dropped.
    "image": ("text", None, 0, False),
    "chart": ("text", None, 0, False),
    "seal": ("text", None, 0, False),
    "header_image": ("text", None, 0, False),
    "footer_image": ("text", None, 0, False),
}


class _Cells(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "tr":
            self.rows.append([])
        elif tag in {"td", "th"}:
            if not self.rows:
                self.rows.append([])
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._cell is not None:
            self.rows[-1].append(" ".join("".join(self._cell).split()))
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def table_text(content: str) -> str:
    if "<t" not in content.lower():
        return content.strip()
    parser = _Cells()
    parser.feed(content)
    parser.close()
    return "\n".join("\t".join(row) for row in parser.rows if any(row)) or html.unescape(re.sub(r"<[^>]+>", " ", content)).strip()


def _number(value: Any) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise malformed()
    return float(value)


def _box(page: int, raw: Any, scale: tuple[float, float], size: tuple[float, float]):
    if not isinstance(raw, list) or len(raw) != 4:
        raise malformed()
    x0, top, x1, bottom = (_number(v) for v in raw)
    (sx, sy), (width, height) = scale, size
    values = (x0 * sx, top * sy, x1 * sx, bottom * sy)
    if not (-_PX_TOLERANCE <= values[0] < values[2] <= width + _PX_TOLERANCE and -_PX_TOLERANCE <= values[1] < values[3] <= height + _PX_TOLERANCE):
        raise malformed()
    clamped = (max(0.0, values[0]), max(0.0, values[1]), min(width, values[2]), min(height, values[3]))
    try:
        return page_box(page, clamped, {page: size})
    except BackendUnavailable:
        raise malformed() from None


def normalize(lines: list[Any], page_sizes: dict[int, tuple[float, float]], selected: set[int]) -> OcrResult:
    """``lines`` are the decoded JSON-lines of the result, in page order."""
    results: list[Any] = []
    for line in lines:
        found = line.get("result") if isinstance(line, dict) else None
        pages = found.get("layoutParsingResults") if isinstance(found, dict) else None
        if not isinstance(pages, list):
            raise malformed()
        results.extend(pages)
    if len(results) != len(page_sizes):
        raise malformed()
    blocks: list[ParsedBlock] = []
    for number, entry in enumerate(results, start=1):
        pruned = entry.get("prunedResult") if isinstance(entry, dict) else None
        listing = pruned.get("parsing_res_list") if isinstance(pruned, dict) else None
        width, height = (pruned.get("width"), pruned.get("height")) if isinstance(pruned, dict) else (None, None)
        if not isinstance(listing, list) or type(width) not in (int, float) or type(height) not in (int, float):
            raise malformed()
        if not (math.isfinite(width) and math.isfinite(height) and width > 0 and height > 0):
            raise malformed()
        size = page_sizes[number]
        scale = (size[0] / width, size[1] / height)
        ordered = []
        for position, item in enumerate(listing):
            if not isinstance(item, dict):
                raise malformed()
            order = item.get("block_order")
            ordered.append((order if type(order) is int else 1_000_000 + position, position, item))
        for _, _, item in sorted(ordered, key=lambda row: (row[0], row[1])):
            label, content = item.get("block_label"), item.get("block_content")
            spec = _LABELS.get(label) if isinstance(label, str) else None
            if spec is None or not isinstance(content, str) or len(content) > 4 * 1024 * 1024:
                raise malformed()
            box = _box(number, item.get("block_bbox"), scale, size)  # every region is validated, kept or not
            kind, layout, level, keeps = spec
            if number not in selected or not keeps:
                continue
            text = table_text(content) if kind == "table" else content.strip()
            if text:
                blocks.append(ParsedBlock(text, kind, (box,), {number: size}, layout_label=layout, heading_level=level))  # type: ignore[arg-type]
    return OcrResult(blocks, len(results))


class PaddleOcr(OcrBase):
    auth_scheme = "bearer"
    max_document_bytes = 100 * 1024 * 1024
    _OPTIONS = '{"useDocOrientationClassify": false, "useDocUnwarping": false, "useChartRecognition": false}'

    def _run(self, client: httpx.Client, content: bytes, page_sizes: dict[int, tuple[float, float]], selected: set[int],
             check: Callable[[], None] | None) -> OcrResult:
        if check is not None:
            check()
        deadline = self._clock() + self.deadline_seconds
        submitted = self._send_json(
            client, "POST", f"{self.api_base}/api/v2/ocr/jobs",
            files={"file": ("source.pdf", content, "application/pdf")}, data={"model": self.model_name, "optionalPayload": self._OPTIONS},
        )
        data = submitted.get("data")
        job = data.get("jobId") if isinstance(data, dict) else None
        if not isinstance(job, str) or not _JOB_ID.fullmatch(job):
            raise malformed()
        status_url = f"{self.api_base}/api/v2/ocr/jobs/{quote(job, safe='')}"  # built here: a provider cannot pick the next address
        while True:
            state = self._send_json(client, "GET", status_url).get("data")
            if not isinstance(state, dict):
                raise malformed()
            name = state.get("state")
            if name == "done":
                links = state.get("resultUrl")
                link = links.get("jsonUrl") if isinstance(links, dict) else None
                if not isinstance(link, str):
                    raise malformed()
                break
            if name == "failed":
                message = state.get("errorMsg")
                raise ModelException(LLMErrorCode.ERROR_INVALID_REQUEST, message=message if isinstance(message, str) and message else "the OCR job failed")
            if name not in {"pending", "running"}:
                raise malformed()
            self._wait(deadline, check)
        body = self._send(client, "GET", link, own_address=False, limit=MAX_RESULT_BYTES, authorized=False)
        try:
            lines = [loads(line) for line in body.decode("utf-8").splitlines() if line.strip()]
        except (ValueError, RecursionError):
            raise malformed() from None
        if not lines:
            raise refused("the OCR job returned no pages")
        return normalize(lines, page_sizes, selected)
