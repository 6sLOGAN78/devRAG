"""XLSX parser (PARSE-10): read-only, cached values, header row repeated per group, cell cap."""

from __future__ import annotations

import zipfile
from collections.abc import Iterator

import openpyxl
from lxml import etree

from rag.parsers.errors import FileDamaged, FileTooLarge, NoReadableText
from rag.parsers.limits import check_ooxml_limits
from rag.parsers.tabletext import render_table
from rag.parsers.types import ParsedBlock, ParseLimits, ParseReport, SourceFile

GROUP_ROWS = 20
_DAMAGE = (zipfile.BadZipFile, KeyError, ValueError, AttributeError, etree.XMLSyntaxError, OSError)


def _extract(source: SourceFile, report: ParseReport, max_cells: int) -> list[ParsedBlock]:
    wb = openpyxl.load_workbook(str(source.path), read_only=True, data_only=True)
    blocks: list[ParsedBlock] = []
    cells = 0
    stopped = False
    try:
        for ws in wb.worksheets:
            header: list[object] | None = None
            group: list[list[object]] = []

            def flush() -> None:
                if group:
                    rows = [header, *group] if header is not None else list(group)
                    blocks.append(ParsedBlock(f"{ws.title}\n{render_table(rows)}", "sheet"))
                    group.clear()

            for row in ws.iter_rows(values_only=True):
                if not any(c is not None and str(c).strip() for c in row):
                    continue
                cells += len(row)
                if cells > max_cells:
                    stopped = True
                    break
                if header is None:
                    header = list(row)
                    continue
                group.append(list(row))
                if len(group) >= GROUP_ROWS:
                    flush()
            flush()
            if header is not None and not blocks_for(blocks, ws.title):
                blocks.append(ParsedBlock(f"{ws.title}\n{render_table([header])}", "sheet"))
            if stopped:
                break
    finally:
        wb.close()
    if stopped:
        report.add_note(f"reading stopped after {max_cells} cells")
    return blocks


def blocks_for(blocks: list[ParsedBlock], title: str) -> bool:
    return any(b.text.startswith(f"{title}\n") for b in blocks)


def _extract_records(source: SourceFile, max_cells: int) -> list[ParsedBlock]:
    from datetime import date, datetime, time

    from rag.parsers.records import MAX_RECORDS, pointer_part, row_record

    wb = openpyxl.load_workbook(str(source.path), read_only=True, data_only=True)
    blocks = []
    cells = 0
    try:
        for ws in wb.worksheets:
            header = None
            for number, row in enumerate(ws.iter_rows(values_only=True), 1):
                values = list(row)
                while values and values[-1] in (None, ""):
                    values.pop()
                if not values:
                    continue
                cells += len(row)
                if cells > max_cells or len(blocks) >= MAX_RECORDS:
                    raise FileTooLarge()
                prefix = "/" + pointer_part(ws.title) + "/" + str(number)
                if header is None:
                    header = values
                    row_record(header, [""] * len(header), prefix)
                    continue
                if len(values) > len(header):
                    raise FileDamaged()
                values += [None] * (len(header) - len(values))
                values = [value.isoformat() if isinstance(value, (datetime, date, time)) else value for value in values]
                record = row_record(header, values, prefix, (number, number))
                blocks.append(ParsedBlock(record.text(), "sheet", record=record, line_range=record.line_range))
    finally:
        wb.close()
    return blocks


MAX_SHEET_COLUMN = 16384
MAX_SHEET_ROW = 1048576


def _merge_ranges(ws, budget: int) -> tuple[list[tuple[int, int, int, int]], int]:
    """Validated ``(min_col, min_row, max_col, max_row)`` merges from the very part the read-only reader streams (audit R2 CR-01).

    The parser never does a non-read-only openpyxl load: that load creates one object per cell of every merge range, every ranged
    hyperlink and every ranged comment reference. Merges are read here instead, from ``ws._get_source()`` (the member openpyxl resolved
    through the workbook relationships, whatever its name), with every element cleared as it ends so no tree is held. A reversed,
    open-ended or out-of-sheet reference is damage; every accepted range adds at least one cell, so the returned area only grows and
    raises ``FileTooLarge`` once it passes ``budget``.
    """
    from openpyxl.utils.cell import range_boundaries

    merges: list[tuple[int, int, int, int]] = []
    area = 0
    with ws._get_source() as handle:
        for _, element in etree.iterparse(handle, events=("end",), resolve_entities=False, load_dtd=False, no_network=True, huge_tree=False):
            if etree.QName(element).localname == "mergeCell":
                c0, r0, c1, r1 = range_boundaries(element.get("ref", ""))
                if None in (c0, r0, c1, r1) or not (1 <= c0 <= c1 <= MAX_SHEET_COLUMN and 1 <= r0 <= r1 <= MAX_SHEET_ROW):
                    raise ValueError("merge range is not a cell range inside the sheet")
                area += (c1 - c0 + 1) * (r1 - r0 + 1)
                if area > budget:
                    raise FileTooLarge()
                merges.append((c0, r0, c1, r1))
            element.clear()
            parent = element.getparent()
            while parent is not None and element.getprevious() is not None:
                del parent[0]
    return merges, area


class _WindowBudget:
    """Everything the Table method will emit, charged per window before any block is built (audit R2 WR-04 follow-ups).

    A window emits its sheet title (the table caption) and a newline, the repeated header rows and its own rows, as plain text with
    " | " between cells, and (header depth + window rows) * columns table cells. Both totals run across all sheets: UTF-8 bytes
    against ``max_text_bytes`` and cells against ``max_cells``. Nothing a window emits is left out of this charge.
    """

    def __init__(self, max_cells: int, max_text_bytes: int) -> None:
        self.max_cells, self.max_text_bytes = max_cells, max_text_bytes
        self.cells = self.bytes = 0

    def charge(self, title: str, columns: int, header_rows: int, header_bytes: int, rows: int, row_bytes: int) -> None:
        self.cells += (header_rows + rows) * columns
        self.bytes += len(title.encode()) + 1 + header_bytes + row_bytes
        if self.cells > self.max_cells or self.bytes > self.max_text_bytes:
            raise FileTooLarge()


def _extract_tables(source, max_cells, max_text_bytes):
    from collections import defaultdict

    from rag.parsers.tables import MAX_TABLE_TEXT, Table, TableCell

    # Read-only only. Untrusted worksheet dimensions are ignored so a forged small range cannot bypass the cap; real cells and merge
    # areas share one budget.
    wb = openpyxl.load_workbook(str(source.path), read_only=True, data_only=True)
    plans = []
    budget = _WindowBudget(max_cells, max_text_bytes)
    seen = total = 0
    try:
        for ws in wb.worksheets:
            merges, area = _merge_ranges(ws, max_cells - seen)
            seen += area
            ws.reset_dimensions()
            grid: list[tuple] = []
            for row in ws.iter_rows(values_only=True):
                seen += len(row)
                if seen > max_cells:
                    raise FileTooLarge()
                grid.append(row)
            while grid and not grid[-1]:
                grid.pop()
            rows = max([len(grid) or 1, *[m[3] for m in merges]])
            columns = max([1, *[len(row) for row in grid], *[m[2] for m in merges]])
            by_row: dict[int, list[tuple[int, int, int, int]]] = defaultdict(list)

            def value(r: int, c: int, merge=None, grid=grid):
                if merge is not None and (c, r) != (merge[0], merge[1]):
                    return None  # a merged cell other than the top-left one holds no value
                row = grid[r - 1] if r <= len(grid) else ()
                return row[c - 1] if c <= len(row) else None

            def merge_at(r: int, c: int, by_row=by_row):
                return next((m for m in by_row.get(r, ()) if m[0] <= c <= m[2]), None)

            if columns > 128:
                raise FileTooLarge()
            for m in merges:
                for r in range(m[1], m[3] + 1):
                    by_row[r].append(m)
            if not any(value(1, c, merge_at(1, c)) is not None for c in range(1, columns + 1)):
                continue
            total += rows * columns
            if total > max_cells:
                raise FileTooLarge()
            depth = max([1, *[m[3] for m in merges if m[1] == 1]])
            if any(m[1] == 1 and m[2] > m[0] for m in merges) and rows > 1 and all(isinstance(value(2, c, merge_at(2, c)), str) for c in range(1, columns + 1)):
                depth = max(depth, 2)
            if depth >= rows:
                continue
            window_rows = min(256, 4096 // columns)
            # A header deeper than half the window would leave a handful of data rows per table and repeat itself many times
            # (a tall, nearly empty merged header); real headers are one to three rows.
            if depth > window_rows // 2:
                raise FileTooLarge()
            data_size = window_rows - depth

            def row_cost(r: int, columns=columns, value=value, merge_at=merge_at) -> tuple[int, int]:
                """Upper bound of (characters, UTF-8 bytes) row ``r`` adds to a window's text; a merge counts on every row it covers.
                Bytes include the plain-text separators (" | " between cells, one newline)."""
                chars, size = 0, 3 * columns + 1
                for c in range(1, columns + 1):
                    merge = merge_at(r, c)
                    if merge is not None and c != merge[0]:
                        continue
                    cell = value(merge[1], merge[0], merge) if merge else value(r, c)
                    text = "" if cell is None else str(cell)
                    if len(text) > 4096:
                        raise FileTooLarge()  # one cell over the table cell limit is too large, not damage (audit R2 WR-04)
                    chars, size = chars + len(text), size + len(text.encode())
                return chars, size

            # Windows hold at most data_size rows and, with the repeated header, at most MAX_TABLE_TEXT characters, so a sheet of
            # ordinary notes becomes several tables instead of being refused (audit R2 WR-04). The header may take at most a quarter
            # of MAX_TABLE_TEXT (16 KiB): that leaves at least 48 KiB of rows per window, so windows stay many rows long and the
            # header is never most of the output, while 128 columns of 128-character headers still fit. Everything each window
            # emits is charged to the budget above before any block of any sheet is built.
            header_chars = header_bytes = 0
            for r in range(1, depth + 1):
                chars, size = row_cost(r)
                header_chars, header_bytes = header_chars + chars, header_bytes + size
            if header_chars > MAX_TABLE_TEXT // 4:
                raise FileTooLarge()
            costs = {r: row_cost(r) for r in range(depth + 1, rows + 1)}
            windows = []
            start = depth + 1
            while start <= rows:
                stop, used = start, header_chars + costs[start][0]
                if used > MAX_TABLE_TEXT:
                    raise FileTooLarge()
                while stop < rows and stop - start + 1 < data_size and used + costs[stop + 1][0] <= MAX_TABLE_TEXT:
                    stop, used = stop + 1, used + costs[stop + 1][0]
                budget.charge(ws.title, columns, depth, header_bytes, stop - start + 1, sum(costs[r][1] for r in range(start, stop + 1)))
                windows.append((start, stop))
                start = stop + 1
            del costs
            plans.append((ws.title, columns, depth, windows, value, merge_at))
    finally:
        wb.close()
    blocks = []
    for title, columns, depth, windows, value, merge_at in plans:
        for start, stop in windows:
            physical = list(range(1, depth + 1)) + list(range(start, stop + 1))
            selected = {r: i for i, r in enumerate(physical)}
            cells = []
            occupied = set()
            for r in physical:
                for c in range(1, columns + 1):
                    if (r, c) in occupied:
                        continue
                    merge = merge_at(r, c)
                    end = min(merge[3], stop if r >= start else depth) if merge else r
                    width = merge[2] - c + 1 if merge else 1
                    cell = value(merge[1], merge[0], merge) if merge else value(r, c)
                    cells.append(TableCell(selected[r], c - 1, "" if cell is None else str(cell), end - r + 1, width, r <= depth))
                    occupied.update((rr, cc) for rr in range(r, end + 1) for cc in range(c, c + width))
            table = Table(len(physical), columns, tuple(cells), title)
            blocks.append(ParsedBlock(table.plain_text(), "table", table=table, line_range=(start, stop)))
    return blocks


def parse(
    source: SourceFile,
    report: ParseReport,
    *,
    page_range: tuple[int, int] | None = None,
    limits: ParseLimits | None = None,
    structured_records: bool = False,
    structured_tables: bool = False,
) -> Iterator[ParsedBlock]:
    del page_range
    limits = limits or ParseLimits()
    check_ooxml_limits(source.path)
    try:
        blocks = (
            _extract_tables(source, limits.xlsx_max_cells, limits.max_text_bytes)
            if structured_tables
            else (_extract_records(source, limits.xlsx_max_cells) if structured_records else _extract(source, report, limits.xlsx_max_cells))
        )
    except _DAMAGE:
        raise FileDamaged() from None
    if not blocks:
        raise NoReadableText()
    return iter(blocks)
