"""Which source blocks, and which of their lines, a slice of joined text came from (audit R2 WR-02 and WR-03).

A chunker joins its blocks into one body and cuts the body into slices. Attaching every block to every slice makes a citation
highlight the whole section, so each slice takes the positions, tables, images and lines of the blocks it overlaps.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import replace
from typing import Any

from rag.parsers.types import ParsedBlock


def line_of(block: ParsedBlock, first: int, last: int, total: int) -> tuple[int, int] | None:
    """Source lines of text lines ``first``..``last`` (0-based) of ``total``; the whole range when the two do not line up."""
    lines = block.line_range
    if lines is None or total != lines[1] - lines[0] + 1:
        return lines
    return lines[0] + first, lines[0] + last


def _narrowed(block: ParsedBlock, start: int, end: int) -> ParsedBlock:
    if block.line_range is None:
        return block
    part = block.text[start:end]
    start += len(part) - len(part.lstrip())
    end = start + len(part.strip())
    total = block.text.rstrip("\n").count("\n") + 1
    return replace(block, line_range=line_of(block, block.text.count("\n", 0, start), block.text.count("\n", 0, end), total))


class JoinedBlocks:
    """The joined text of some blocks, able to answer which blocks a character slice came from."""

    def __init__(self, blocks: Iterable[ParsedBlock], separator: str = "\n") -> None:
        self._blocks = list(blocks)
        self._starts: list[int] = []
        self._ends: list[int] = []
        position = 0
        for block in self._blocks:
            self._starts.append(position)
            self._ends.append(position + len(block.text))
            position += len(block.text) + len(separator)
        self.text = separator.join(block.text for block in self._blocks)

    def within(self, start: int, end: int) -> list[ParsedBlock]:
        """Blocks overlapping ``[start, end)``. Text-less blocks (figures) belong to the slice that contains their position."""
        if start <= 0:
            start = 0
        if end >= len(self.text):
            end = len(self.text) + 1  # a trailing figure sits exactly at the end
        found = []
        for index in range(bisect_left(self._ends, start), bisect_right(self._starts, end)):
            block, first, last = self._blocks[index], self._starts[index], self._ends[index]
            if not block.text.strip():
                if start <= first < end:
                    found.append(block)
                continue
            low, high = max(start, first) - first, min(end, last) - first
            if low < high and block.text[low:high].strip():
                found.append(_narrowed(block, low, high))
        return found

    def split(self, pieces: Sequence[str]) -> list[list[ParsedBlock]]:
        """The blocks of each piece, for consecutive pieces that join back to ``text``."""
        found, position = [], 0
        for number, piece in enumerate(pieces):
            stop = len(self.text) if number == len(pieces) - 1 else position + len(piece)
            found.append(self.within(position, stop))
            position = stop
        return found


def _merged_lines(blocks: Sequence[ParsedBlock]) -> tuple[tuple[int, int], ...]:
    """Line ranges in order, without repeats; ranges that touch or overlap become one."""
    merged: list[tuple[int, int]] = []
    for block in blocks:
        lines = block.line_range
        if lines is None or lines in merged:
            continue
        if merged and merged[-1][0] <= lines[0] <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], lines[1]))
        else:
            merged.append(lines)
    return tuple(merged)


def evidence(blocks: Sequence[ParsedBlock], carried: Sequence[ParsedBlock] = ()) -> dict[str, Any]:
    """The ``Chunk`` source fields of these blocks. ``carried`` blocks give only their images: their text is a repeated label."""
    return {
        "positions": tuple(dict.fromkeys(box for block in blocks for box in block.boxes)),
        "page_sizes": {page: size for block in blocks for page, size in block.page_sizes.items()},
        "tables": tuple(block.table for block in blocks if block.table is not None),
        "image_ids": tuple(dict.fromkeys(identifier for block in [*carried, *blocks] for identifier in block.image_ids)),
        "source_lines": _merged_lines(blocks),
    }
