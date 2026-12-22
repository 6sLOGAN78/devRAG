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


def _workbook(path, tail: str, *, sheet_part: str | None = None) -> None:
    """A 2x2 workbook whose sheet XML gets ``tail`` after ``</sheetData>``; ``sheet_part`` renames the sheet member (rels follow)."""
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
            data, name = src.read(info), info.filename
            if name == "xl/worksheets/sheet1.xml":
                data = data.replace(b"</sheetData>", b"</sheetData>" + tail.encode(), 1)
                name = sheet_part or name
            elif sheet_part and name == "xl/_rels/workbook.xml.rels":
                data = data.replace(b"/xl/worksheets/sheet1.xml", f"/{sheet_part}".encode()).replace(b"worksheets/sheet1.xml", sheet_part[3:].encode())
                assert sheet_part[3:].encode() in data
            elif sheet_part and name == "[Content_Types].xml":
                data = data.replace(b"/xl/worksheets/sheet1.xml", f"/{sheet_part}".encode())
            dst.writestr(name, data)


def _merges(*refs: str) -> str:
    return f'<mergeCells count="{len(refs)}">' + "".join(f'<mergeCell ref="{r}"/>' for r in refs) + "</mergeCells>"


def _workbook_with_merge(path, ref: str) -> None:
    _workbook(path, _merges(ref))


@pytest.fixture
def read_only_loads(monkeypatch):
    """Fail the test if the parser ever does a non-read-only openpyxl load (it expands merges, hyperlinks and comment ranges)."""
    from rag.parsers import xlsx

    real = xlsx.openpyxl.load_workbook

    def guarded(filename, *args, **kwargs):
        assert kwargs.get("read_only") is True, "a non-read-only load expands cell ranges and must not be reached"
        return real(filename, *args, **kwargs)

    monkeypatch.setattr(xlsx.openpyxl, "load_workbook", guarded)


def _tables(path):
    from rag.parsers import xlsx

    return list(xlsx.parse(SourceFile(path, "xlsx", path.stat().st_size), ParseReport(), structured_tables=True))


def test_xlsx_table_method_refuses_a_huge_merge_range_before_the_full_load(tmp_path, read_only_loads):
    path = tmp_path / "merge.xlsx"
    _workbook_with_merge(path, "C3:Z400000")
    assert path.stat().st_size < 16 * 1024
    with pytest.raises(FileTooLarge):
        _tables(path)


def test_xlsx_merge_in_a_sheet_part_without_an_xml_name_is_still_bounded(tmp_path, read_only_loads):
    path = tmp_path / "renamed.xlsx"
    _workbook(path, _merges("C3:Z400000"), sheet_part="xl/worksheets/sheet1.bin")
    with zipfile.ZipFile(path) as z:
        assert "xl/worksheets/sheet1.bin" in z.namelist() and "xl/worksheets/sheet1.xml" not in z.namelist()
    with pytest.raises(FileTooLarge):
        _tables(path)


@pytest.mark.parametrize("refs", [("A1:XFD1048576", "C400000:Z3"), ("A1048576:XFD1", "A1:XFD1048576"), ("C400000:Z3",), ("Z3:C4",), ("A1:A1048577",), ("A1",)])
def test_xlsx_reversed_out_of_sheet_or_single_cell_merge_refs_are_damaged_not_counted_down(tmp_path, read_only_loads, refs):
    from rag.parsers.errors import FileDamaged

    path = tmp_path / "reversed.xlsx"
    _workbook(path, _merges(*refs))
    if refs == ("A1",):
        assert _tables(path)  # a one-cell reference is a valid (degenerate) range, not an error
        return
    with pytest.raises((FileDamaged, FileTooLarge)) as refused:
        _tables(path)
    if len(refs) == 1:
        assert isinstance(refused.value, FileDamaged)


def test_xlsx_huge_hyperlink_and_comment_ranges_are_never_expanded(tmp_path, read_only_loads):
    path = tmp_path / "links.xlsx"
    tail = ('<hyperlinks><hyperlink ref="C3:Z400000" location="Data!A1" display="x"/></hyperlinks>')
    _workbook(path, tail)
    blocks = _tables(path)
    assert blocks and "Lighthouse" in blocks[0].text


def test_xlsx_table_method_still_reads_a_small_merged_header(tmp_path, read_only_loads):
    path = tmp_path / "small-merge.xlsx"
    _workbook_with_merge(path, "A1:B1")
    blocks = _tables(path)
    assert blocks and "Lighthouse" in blocks[0].text
    cells = blocks[0].table.cells
    assert any(c.text == "Site" and c.colspan == 2 and c.header for c in cells)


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


def test_epub_node_budget_counts_attributes_too():
    from rag.parsers import epub_archive

    attrs = " ".join(f'a{i}=""' for i in range(200))
    data = ("<r>" + f"<e {attrs}/>" * (epub_archive.MAX_NODES // 200 + 5) + "</r>").encode()
    assert len(data) <= epub_archive.MAX_XML_BYTES
    with pytest.raises(ArchiveLimitsExceeded):
        epub_archive.xml(data)


def _book(repo_root, tmp_path, changes):
    with zipfile.ZipFile(repo_root / "test/fixtures/phase6/book-original.epub") as z:
        members = {n: z.read(n) for n in z.namelist()}
    members.update(changes)
    path = tmp_path / "book.epub"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, value in members.items():
            z.writestr(name, value)
    return path


def _parse_epub(path):
    from rag.parsers import epub

    return list(epub.parse(SourceFile(path, "epub", path.stat().st_size), ParseReport()))


def test_epub_consumer_reads_xml_members_through_the_same_bounded_reader(repo_root, tmp_path, monkeypatch):
    """Guard and consumer agree: no member is read whole with ZipFile.read, whatever its name."""
    path = _book(repo_root, tmp_path, {})
    monkeypatch.setattr(zipfile.ZipFile, "read", lambda *a, **k: (_ for _ in ()).throw(AssertionError("unbounded ZipFile.read")))
    assert _parse_epub(path)


def test_epub_oversized_spine_member_with_a_non_xml_name_is_refused(repo_root, tmp_path):
    """The archive guard parses members by XML-looking name; a spine item named .html is parsed only by the consumer, which must
    apply the same byte cap with a bounded read (declared sizes are not trusted)."""
    from rag.parsers import epub_archive

    with zipfile.ZipFile(repo_root / "test/fixtures/phase6/book-original.epub") as z:
        members = {n: z.read(n) for n in z.namelist()}
    opf = members.pop("OPS/book.opf").decode().replace('href="z-lighthouse.xhtml"', 'href="z-lighthouse.html"')
    members.pop("OPS/z-lighthouse.xhtml")
    members["OPS/book.opf"] = opf.encode()
    members["OPS/z-lighthouse.html"] = (b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>'
                                        + base64.b64encode(os.urandom(epub_archive.MAX_XML_BYTES)) + b"</p></body></html>")
    path = tmp_path / "renamed.epub"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, value in members.items():
            z.writestr(name, value)
    with pytest.raises(ArchiveLimitsExceeded):
        _parse_epub(path)


# ---------------------------------------------------------------- CR-05: figure layout on a page range without figures


def test_figure_layout_task_with_text_but_no_figures_returns_the_text_unchanged():
    from rag.parsers.backends.figure import caption_figures
    from rag.parsers.types import PageBox, ParsedBlock

    sizes = {13: (200.0, 300.0)}
    blocks = [ParsedBlock("Chapter two: the harbor wall is 52 metres long.", boxes=(PageBox(13, 20, 20, 180, 40),), page_sizes=sizes),
              ParsedBlock("Owner 73 keeps the light.", boxes=(PageBox(13, 20, 50, 180, 70),), page_sizes=sizes)]
    calls = []
    result = caption_figures(blocks, lambda *args: calls.append(args) or "never", lambda: None)
    assert result == blocks and calls == []


def test_figure_layout_task_with_neither_text_nor_figures_is_still_no_readable_text():
    from rag.parsers.backends.figure import caption_figures
    from rag.parsers.errors import NoReadableText
    from rag.parsers.types import ParsedBlock

    with pytest.raises(NoReadableText):
        caption_figures([ParsedBlock("   ")], lambda *args: "never", lambda: None)
