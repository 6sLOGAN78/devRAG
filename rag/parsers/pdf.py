"""PDF boundary: native implementation is lazy and remote selection never falls back."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from common.settings import Settings
from rag.parsers.types import OPERATOR_PDF_BACKENDS, ParsedBlock, ParseLimits, ParseReport, SourceFile

OCR_BACKENDS = frozenset({"paddleocr", "mistral"})
# Drivers whose provider API has no page selection: they are sent only the task's pages, cut by DeepDoc (audit R2 CR-03). Mistral takes
# a ``pages`` list and is billed for those only, so it keeps the whole document.
_RANGE_UPLOAD_BACKENDS = frozenset({"paddleocr"})


def _shift_pages(block: ParsedBlock, offset: int) -> ParsedBlock:
    """Move a block from the cut document's page numbers back to the source document's."""
    from dataclasses import replace

    return replace(
        block,
        boxes=tuple(replace(box, page=box.page + offset) for box in block.boxes),
        page_sizes={page + offset: size for page, size in block.page_sizes.items()},
        assets=tuple(replace(asset, page=asset.page + offset) if asset.page is not None else asset for asset in block.assets),
    )


def _parse_with_ocr(source: SourceFile, report: ParseReport, backend: str, page_range: tuple[int, int] | None,
                    limits: ParseLimits | None, settings: Settings | None, ocr: Callable[..., list[ParsedBlock]] | None) -> list[ParsedBlock]:
    """A tenant OCR model reads the whole PDF; page sizes come from DeepDoc. No operation supplied or no DeepDoc: refuse, never fall back."""
    from rag.parsers.deepdoc_client import DeepDocClient, NativeUnavailable
    from rag.parsers.errors import FileTooLarge

    if ocr is None or settings is None or not settings.deepdoc.url:
        raise NativeUnavailable()
    limit = limits or ParseLimits()
    info = DeepDocClient(settings.deepdoc).document_info(source.path, page_sizes=True)
    raw = info.get("page_sizes")
    total = info["pages_total"]
    if not isinstance(raw, dict) or len(raw) != total or not 1 <= total <= limit.max_pages:
        raise NativeUnavailable()
    try:
        sizes = {int(key): (float(value[0]), float(value[1])) for key, value in raw.items()}
    except (TypeError, ValueError, IndexError):
        raise NativeUnavailable() from None
    start, end = page_range if page_range is not None else (0, total)
    selected = set(range(max(0, start) + 1, min(total, end) + 1))
    if set(sizes) != set(range(1, total + 1)) or not selected:
        raise NativeUnavailable()
    first, last = min(selected), max(selected)
    if backend in _RANGE_UPLOAD_BACKENDS and (first, last) != (1, total):
        content = DeepDocClient(settings.deepdoc).select_pages(source.path, first - 1, last)
        offset = first - 1
        local = ocr(content, {page - offset: sizes[page] for page in selected}, {page - offset for page in selected})
        blocks = [_shift_pages(block, offset) for block in local]
    else:
        blocks = ocr(source.path.read_bytes(), sizes, selected)
    text_bytes = sum(len(block.text.encode()) for block in blocks)
    if text_bytes > limit.max_text_bytes:
        raise FileTooLarge()
    with_text = {page for block in blocks if block.text.strip() for page in block.page_sizes}
    report.pages_total, report.pages_without_text = len(selected), len(selected - with_text)
    report.layout_backend, report.layout_regions = backend, len(blocks)
    return blocks


def _native():
    from deepdoc import pdf

    return pdf


def __getattr__(name: str) -> Any:
    # Backward-compatible constants/geometry for direct parser tests and local tools.
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(_native(), name)


def count_pages(path: Path, *, settings: Settings | None = None) -> int:
    if settings is not None and settings.deepdoc.url:
        from rag.parsers.deepdoc_client import DeepDocClient

        return DeepDocClient(settings.deepdoc).document_info(path)["pages_total"]
    return _native().count_pages(path)


def parse(source: SourceFile, report: ParseReport, *, page_range: tuple[int, int] | None = None,
          limits: ParseLimits | None = None, settings: Settings | None = None,
          parser_config: dict[str, Any] | None = None, ocr: Callable[..., list[ParsedBlock]] | None = None) -> Iterator[ParsedBlock]:
    backend = (parser_config or {}).get("layout_recognize")
    if backend in OCR_BACKENDS:
        return iter(_parse_with_ocr(source, report, backend, page_range, limits, settings, ocr))
    if settings is not None and settings.deepdoc.url:
        from rag.parsers.deepdoc_client import DeepDocClient

        return iter(DeepDocClient(settings.deepdoc).parse(source, report, page_range=page_range, limits=limits, parser_config=parser_config))
    if backend in ("figure", *OPERATOR_PDF_BACKENDS):
        from rag.parsers.deepdoc_client import NativeUnavailable

        raise NativeUnavailable()
    return _native().parse(source, report, page_range=page_range, limits=limits)


def rasterize_page(path: Path, index: int, zoom: float = 3.0, *, target_width: int | None = None):
    """Legacy/local tools only; remote product previews use raw JPEG through DeepDocClient."""
    return _native().rasterize_page(path, index, zoom, target_width=target_width)


def thumbnail_data_url(path: Path, max_chars: int = 16384, *, settings: Settings | None = None) -> str:
    if settings is not None and settings.deepdoc.url:
        from rag.parsers.deepdoc_client import DeepDocClient

        return DeepDocClient(settings.deepdoc).document_info(path, thumbnail=True)["thumbnail"]
    return _native().thumbnail_data_url(path, max_chars)
