"""Attach vision captions to the extracted PDF figures they describe."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace

from rag.parsers.errors import NoReadableText
from rag.parsers.types import PageBox, ParsedBlock

_TAG = re.compile(r"<\s*/?\s*[A-Za-z][^>]*>")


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
            caption = describe(image.content, context).strip()
            if not caption or len(caption) > 1024 or _TAG.search(caption):
                raise NoReadableText()
            captions[image.sha256] = caption
        caption = captions[image.sha256]
        result.append(replace(block, text=caption, kind="image", assets=(replace(image, caption=caption),)))
    if not captions:
        raise NoReadableText()
    return result
