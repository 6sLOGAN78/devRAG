"""Naive chunker (CHUNK-02): cut at delimiter characters, merge units up to a token budget, repeat an overlap.

The delimiter string is a set of literal characters scanned linearly. It is never compiled as a regular expression
(T-04-06-01), so no user setting can cause catastrophic backtracking.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace

from rag.chunking.types import Chunk
from rag.nlp.token_count import count_tokens, split_at_tokens, tail_tokens
from rag.parsers.types import PageBox, ParsedBlock

MAX_OVERLAP_PERCENT = 50


@dataclass(frozen=True)
class NaiveConfig:
    chunk_token_num: int = 512
    delimiter: str = "\n!?;。；！？"
    overlapped_percent: int = 0


def split_units(text: str, delimiter: str) -> list[str]:
    """Cut after each delimiter character, keeping the delimiter with the unit before it."""
    marks = frozenset(delimiter)
    units: list[str] = []
    start = 0
    for i, ch in enumerate(text):
        if ch in marks:
            units.append(text[start : i + 1])
            start = i + 1
    if start < len(text):
        units.append(text[start:])
    return units


class _Builder:
    def __init__(self) -> None:
        self.text = ""
        self.boxes: list[PageBox] = []
        self.sizes: dict[int, tuple[float, float]] = {}
        self.tables = []
        self.image_ids = []
        self.source_lines = []
        self.fresh = False  # True once a real unit (not only an overlap tail) was added

    def add_meta(self, block: ParsedBlock) -> None:
        for box in block.boxes:
            if box not in self.boxes:
                self.boxes.append(box)
        self.sizes.update(block.page_sizes)
        if block.line_range is not None and block.line_range not in self.source_lines:
            self.source_lines.append(block.line_range)
        for identifier in block.image_ids:
            if identifier not in self.image_ids:
                self.image_ids.append(identifier)
        if block.table is not None and block.table not in self.tables:
            self.tables.append(block.table)


def chunk(blocks: Iterable[ParsedBlock], cfg: NaiveConfig) -> Iterator[Chunk]:
    limit = max(1, cfg.chunk_token_num)
    overlap = min(max(cfg.overlapped_percent, 0), MAX_OVERLAP_PERCENT)
    cur = _Builder()
    index = 0
    # Image-only blocks (a figure with no caption text) carry image ids and boxes but no units. They join the chunk being built, or
    # the next chunk that receives text, or, at the very end, the last chunk (audit R2 WR-01), so the stored asset stays referenced.
    pending: list[ParsedBlock] = []
    held: Chunk | None = None

    def emit(builder: _Builder, text: str) -> Chunk | None:
        nonlocal index, held
        if not text.strip():
            return None
        made = Chunk(text, tuple(builder.boxes), dict(builder.sizes), count_tokens(text), index, tables=tuple(builder.tables),
                     image_ids=tuple(builder.image_ids), source_lines=tuple(builder.source_lines))
        index += 1
        previous, held = held, made
        return previous

    def attach(builder: _Builder, block: ParsedBlock) -> None:
        for waiting in pending:
            builder.add_meta(waiting)
        pending.clear()
        builder.add_meta(block)

    def restart(previous: str) -> _Builder:
        fresh = _Builder()
        if overlap:
            fresh.text = tail_tokens(previous, count_tokens(previous) * overlap // 100)
        return fresh

    for block in blocks:
        if not block.text.strip() and (block.image_ids or block.assets):
            if cur.fresh:
                cur.add_meta(block)
            else:
                pending.append(block)
            continue
        units = split_units(block.text, cfg.delimiter)
        if cur.fresh and cur.text and not cur.text[-1].isspace():
            cur.text += "\n"  # blocks are separate paragraphs
        for unit in units:
            if not unit.strip():
                if cur.fresh and count_tokens(cur.text + unit) <= limit:
                    cur.text += unit
                continue
            candidate = cur.text + unit
            if count_tokens(candidate) <= limit:
                cur.text = candidate
                cur.fresh = True
                attach(cur, block)
                continue
            if cur.fresh:
                made = emit(cur, cur.text)
                if made:
                    yield made
                cur = restart(cur.text)
            else:
                cur = _Builder()  # drop a lone overlap tail that would crowd out the unit
            candidate = cur.text + unit
            if count_tokens(candidate) <= limit:
                cur.text = candidate
                cur.fresh = True
                attach(cur, block)
                continue
            cur = _Builder()
            pieces = split_at_tokens(unit, limit)
            for piece in pieces[:-1]:
                solo = _Builder()
                attach(solo, block)
                made = emit(solo, piece)
                if made:
                    yield made
            cur.text = pieces[-1]
            cur.fresh = True
            attach(cur, block)
    if cur.fresh:
        made = emit(cur, cur.text)
        if made:
            yield made
    if held is not None:
        if pending:
            tail = _Builder()
            tail.boxes, tail.sizes = list(held.positions), dict(held.page_sizes)
            tail.tables, tail.image_ids, tail.source_lines = list(held.tables), list(held.image_ids), list(held.source_lines)
            for waiting in pending:
                tail.add_meta(waiting)
            held = replace(held, positions=tuple(tail.boxes), page_sizes=tail.sizes, tables=tuple(tail.tables), image_ids=tuple(tail.image_ids),
                           source_lines=tuple(tail.source_lines))
        yield held
