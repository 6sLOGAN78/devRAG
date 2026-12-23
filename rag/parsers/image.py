"""Normalize images in DeepDoc and read their text there. A vision model describes a picture only when one is chosen for it (R-270)."""

from rag.parsers.types import ParsedBlock, PageBox
from rag.parsers.errors import FileTooLarge, PictureHasNoText
from rag.parsers.deepdoc_client import DeepDocClient, NativeUnavailable


def caption_model(parser_config) -> str:
    """The vision model chosen for this picture, or "" to read its text locally. Never the workspace default: captions are paid calls."""
    config = parser_config or {}
    return "" if config.get("picture_ocr_only", False) else config.get("image_model") or ""


def parse(source, report, *, page_range=None, limits=None, settings=None, parser_config=None):
    if settings is None or not settings.deepdoc.url:
        raise NativeUnavailable()
    if source.size > 16 * 1024 * 1024:
        raise FileTooLarge()
    with source.path.open("rb") as stream:
        content = stream.read(16 * 1024 * 1024 + 1)
    if len(content) > 16 * 1024 * 1024:
        raise FileTooLarge()
    client = DeepDocClient(settings.deepdoc)
    asset = client.normalize_image(content)
    captioned = bool(caption_model(parser_config))
    if captioned:
        from rag.llm.vision_model import MAX_IMAGE_BYTES

        if len(asset.content) > MAX_IMAGE_BYTES:
            raise FileTooLarge()
    text = ""
    boxes = ()
    sizes = {}
    if not captioned:
        result = client.ocr_image(asset.content)
        text = "\n".join(span["text"] for span in result["spans"])
        if not text.strip():
            raise PictureHasNoText()
        boxes = tuple(PageBox(1, *span["box"]) for span in result["spans"])
        sizes = {1: (result["width"], result["height"])}
    report.pages_total = 1
    return iter([ParsedBlock(text, "image", boxes=boxes, page_sizes=sizes, assets=(asset,))])
