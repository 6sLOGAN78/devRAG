"""Attach vision captions to extracted document figures."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace

from rag.parsers.errors import NoReadableText
from rag.parsers.types import PageBox, ParsedBlock

# A tag starts right after "<" (no space), as HTML requires; "revenue < budget and cost > plan" is plain text, not markup (audit R2
# WR-06). Captions are stored literally; renderers escape chunk text.
_TAG = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>")


def _plain_caption(describe: Callable[[bytes, str], str], content: bytes, context: str) -> str:
    caption = describe(content, context).strip()
    if not caption or len(caption) > 1024 or _TAG.search(caption):
        raise NoReadableText()
    return caption


def caption_figures(blocks: list[ParsedBlock], describe: Callable[[bytes, str], str], check: Callable[[], None]) -> list[ParsedBlock]:
    by_page: dict[int, list[tuple[PageBox, str]]] = {}
    for block in blocks:
        if block.text.strip():
            for box in block.boxes:
                by_page.setdefault(box.page, []).append((box, block.text))

    captions: dict[str, str] = {}
    result = []
    for block in blocks:
        check()
        if block.layout_label != "Figure" or not block.assets or not block.boxes:
            result.append(block)
            continue
        box = block.boxes[0]
        image = block.assets[0]
        if image.kind != "image" or image.page != box.page:
            raise NoReadableText()
        if image.sha256 not in captions:
            candidates = [(other, text) for other, text in by_page.get(box.page, []) if other.x0 < box.x1 and other.x1 > box.x0]
            closest = sorted(candidates, key=lambda match: min(abs(match[0].bottom - box.top), abs(match[0].top - box.bottom)))[:3]
            context = "\n".join(dict.fromkeys(text[:512] for _, text in closest))[:1024]
            captions[image.sha256] = _plain_caption(describe, image.content, context)
        caption = captions[image.sha256]
        result.append(replace(block, text=caption, kind="image", assets=(replace(image, caption=caption),)))
    # A 12-page task range with no figure is ordinary for a layout backend: keep its text (audit R2 CR-05). Only a range that has
    # neither a caption nor any text is unreadable.
    if not captions and not any(block.text.strip() for block in result):
        raise NoReadableText()
    return result


def caption_office_figures(blocks: list[ParsedBlock], describe: Callable[[bytes, str], str], check: Callable[[], None]) -> list[ParsedBlock]:
    """Retain the original paragraph/slide and attach one description per unique image."""
    captions: dict[str, str] = {}
    result = []
    for block in blocks:
        assets = []
        descriptions = []
        for asset in block.assets:
            check()
            if asset.kind == "image":
                if asset.sha256 not in captions:
                    captions[asset.sha256] = _plain_caption(describe, asset.content, block.text[:1024])
                caption = captions[asset.sha256]
                asset = replace(asset, caption=caption)
                descriptions.append(caption)
            assets.append(asset)
        if descriptions:
            text = "\n".join(part for part in (block.text, *dict.fromkeys(descriptions)) if part)
            block = replace(block, text=text, assets=tuple(assets))
        result.append(block)
    return result
