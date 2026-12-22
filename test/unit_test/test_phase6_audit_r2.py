"""Regression tests for the Phase 6 adversarial parser review (R2, 2026-12-22).

Each test reproduces one audited defect with a small synthesized hostile or ordinary input. Memory-exhaustion cases assert that the
guard refuses before the expensive load is reached; none of them allocates the memory the original reproduction did.
"""

from __future__ import annotations

import io
import zipfile

import pytest

from rag.parsers.errors import FileTooLarge
from rag.parsers.types import ParseReport, SourceFile

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------- CR-01: XLSX merged-cell expansion


def _workbook_with_merge(path, ref: str) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["Site", "Height"])
    ws.append(["Lighthouse", 52])
    buffer = io.BytesIO()
    wb.save(buffer)
    with zipfile.ZipFile(buffer) as src, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "xl/worksheets/sheet1.xml":
                data = data.replace(b"</sheetData>", f'</sheetData><mergeCells count="1"><mergeCell ref="{ref}"/></mergeCells>'.encode(), 1)
                assert b"mergeCell ref" in data
            dst.writestr(info, data)


def test_xlsx_table_method_refuses_a_huge_merge_range_before_the_full_load(tmp_path, monkeypatch):
    from rag.parsers import xlsx

    path = tmp_path / "merge.xlsx"
    _workbook_with_merge(path, "C3:Z400000")
    assert path.stat().st_size < 16 * 1024
    real = xlsx.openpyxl.load_workbook

    def guarded(filename, *args, **kwargs):
        assert kwargs.get("read_only") is True, "a non-read-only load expands every merged cell and must not be reached"
        return real(filename, *args, **kwargs)

    monkeypatch.setattr(xlsx.openpyxl, "load_workbook", guarded)
    with pytest.raises(FileTooLarge):
        list(xlsx.parse(SourceFile(path, "xlsx", path.stat().st_size), ParseReport(), structured_tables=True))


def test_xlsx_table_method_still_reads_a_small_merged_header(tmp_path):
    from rag.parsers import xlsx

    path = tmp_path / "small-merge.xlsx"
    _workbook_with_merge(path, "A1:B1")
    blocks = list(xlsx.parse(SourceFile(path, "xlsx", path.stat().st_size), ParseReport(), structured_tables=True))
    assert blocks and "Lighthouse" in blocks[0].text
