"""Regression tests for the Phase 6 adversarial parser review (R2, 2026-12-22).

Each test reproduces one audited defect with a small synthesized hostile or ordinary input. Memory-exhaustion cases assert that the
guard refuses before the expensive load is reached; none of them allocates the memory the original reproduction did.
"""

from __future__ import annotations

import base64
import io
import os
import zipfile

import pytest

from rag.parsers.errors import ArchiveLimitsExceeded, FileTooLarge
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


# ---------------------------------------------------------------- CR-02: EPUB XML node cap enforced during the parse


def test_epub_xml_node_cap_is_enforced_while_parsing_not_after_building_the_tree(monkeypatch):
    from rag.parsers import epub_archive

    def full_tree(*args, **kwargs):
        raise AssertionError("the whole tree was built before the node cap was checked")

    monkeypatch.setattr(epub_archive.etree, "fromstring", full_tree)
    monkeypatch.setattr(epub_archive.etree, "XML", full_tree)
    data = b"<r>" + b"<a/>" * (epub_archive.MAX_NODES + 10) + b"</r>"
    with pytest.raises(ArchiveLimitsExceeded):
        epub_archive.xml(data)


def test_epub_xml_member_over_the_byte_cap_is_refused_before_it_is_parsed(monkeypatch):
    from rag.parsers import epub_archive

    def parsed(*args, **kwargs):
        raise AssertionError("an oversized XML member reached the parser")

    monkeypatch.setattr(epub_archive.etree, "iterparse", parsed)
    monkeypatch.setattr(epub_archive.etree, "fromstring", parsed)
    with pytest.raises(ArchiveLimitsExceeded):
        epub_archive.xml(b"<r>" + b"x" * epub_archive.MAX_XML_BYTES + b"</r>")


def test_epub_archive_refuses_an_oversized_xml_member_without_reading_it(tmp_path, monkeypatch):
    from rag.parsers import epub_archive

    path = tmp_path / "big.epub"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip")
        # Random text keeps the member under the 200:1 ratio cap, so only the per-member XML byte cap can refuse it.
        z.writestr("OPS/unused.xml", b"<r>" + base64.b64encode(os.urandom(epub_archive.MAX_XML_BYTES * 3 // 4 + 3)) + b"</r>")
    with zipfile.ZipFile(path) as z:
        monkeypatch.setattr(z, "read", lambda *a, **k: (_ for _ in ()).throw(AssertionError("oversized member was read whole")))
        with pytest.raises(ArchiveLimitsExceeded):
            epub_archive.check_archive(z)


def test_epub_xml_still_returns_the_parsed_root():
    from rag.parsers import epub_archive

    root = epub_archive.xml(b'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><body><p>Lighthouse 52</p></body></html>')
    assert root.tag == "{http://www.w3.org/1999/xhtml}html" and "".join(root.itertext()) == "Lighthouse 52"


# ---------------------------------------------------------------- CR-04: HTML text outside p/li is kept


def _markup_texts(markup: str) -> list[str]:
    from rag.parsers.html import parse_markup

    return [block.text for block in parse_markup(markup.encode("utf-8"))]


def test_html_keeps_div_text_when_a_list_is_present_gmail_body():
    texts = _markup_texts('<html><body><div dir="ltr"><div>Hi Bob, the invoice total is 4200 EUR.</div><div>Items:</div>'
                          "<ul><li>apples</li></ul></div></body></html>")
    joined = "\n".join(texts)
    assert "the invoice total is 4200 EUR." in joined and "Items:" in joined and "apples" in joined
    assert joined.index("4200 EUR") < joined.index("Items:") < joined.index("apples")


def test_html_keeps_lead_text_before_a_nested_paragraph_without_duplicating_it():
    texts = _markup_texts("<ul><li>Lead text <p>inner para</p> tail</li></ul>")
    joined = " ".join(texts)
    assert "Lead text" in joined and "inner para" in joined and "tail" in joined
    assert joined.count("inner para") == 1 and joined.index("Lead text") < joined.index("inner para") < joined.index("tail")


def test_html_bare_body_text_td_and_headings_survive_next_to_paragraphs():
    from rag.parsers.html import parse_markup

    blocks = parse_markup(b"<body>Opening line<h2>Owner</h2><p>Para</p><table><tr><td>Cell <b>52</b></td><td>73</td></tr></table>"
                          b"<span>Closing span</span><script>secret()</script></body>")
    texts = [b.text for b in blocks]
    assert texts == ["Opening line", "Owner", "Para", "Cell 52\t73", "Closing span"]
    assert blocks[1].kind == "heading" and blocks[1].heading_level == 2
