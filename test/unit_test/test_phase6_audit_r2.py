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


# ---------------------------------------------------------------- CR-03: PaddleOCR receives only the task's pages


def _pdf(pages: int) -> bytes:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument.new()
    try:
        for index in range(pages):
            document.new_page(600 + index, 400).close()  # distinct widths let a test see which pages were kept
        buffer = io.BytesIO()
        document.save(buffer)
    finally:
        document.close()
    return buffer.getvalue()


def _page_widths(content: bytes) -> list[float]:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(content)
    try:
        return [round(document[i].get_size()[0]) for i in range(len(document))]
    finally:
        document.close()


def test_deepdoc_pages_operation_returns_only_the_selected_range():
    from deepdoc import pdf_service

    selected = pdf_service.process("pages", _pdf(30), {"start": 12, "end": 24}, None)
    assert isinstance(selected, bytes) and selected.startswith(b"%PDF-")
    assert _page_widths(selected) == [600 + i for i in range(12, 24)]


@pytest.mark.parametrize("options", [{"start": 24, "end": 12}, {"start": 30, "end": 31}, {"start": 0, "end": 0}])
def test_deepdoc_pages_operation_refuses_an_empty_or_out_of_range_selection(options):
    from deepdoc import pdf_service
    from deepdoc.model_runtime import NativeError

    with pytest.raises(NativeError):
        pdf_service.process("pages", _pdf(30), options, None)


async def test_deepdoc_server_serves_selected_pages_as_a_pdf():
    from io import BytesIO

    from werkzeug.datastructures import FileStorage

    from deepdoc import pdf_service, server

    token = "test-only-native-service-token-0001"
    runtime = type("Runtime", (), {"ocr": lambda self, c: {}, "process_pdf": lambda self, op, content, options: pdf_service.process(op, content, options, self)})()
    response = await server.create_app(runtime, token).test_client().post(
        "/v1/document/pages", headers={"Authorization": f"Bearer {token}"},
        files={"file": FileStorage(stream=BytesIO(_pdf(30)), filename="source.bin", content_type="application/octet-stream")},
        form={"options": '{"start": 12, "end": 24}'})
    assert response.status_code == 200 and response.mimetype == "application/pdf"
    assert len(_page_widths(await response.get_data())) == 12


def test_deepdoc_client_select_pages_checks_the_answer_is_a_pdf(tmp_path):
    import httpx

    from common.settings import DeepDocSettings
    from deepdoc import pdf_service
    from rag.parsers.deepdoc_client import DeepDocClient, NativeUnavailable

    path = tmp_path / "source.pdf"
    path.write_bytes(_pdf(30))

    def service(request):
        assert request.url.path == "/v1/document/pages" and b'{"start": 12, "end": 24}' in request.read()
        return httpx.Response(200, content=pdf_service.process("pages", path.read_bytes(), {"start": 12, "end": 24}, None),
                              headers={"content-type": "application/pdf"})

    settings = DeepDocSettings(url="http://deepdoc", api_token="x" * 24)
    assert len(_page_widths(DeepDocClient(settings, transport=httpx.MockTransport(service)).select_pages(path, 12, 24))) == 12
    lying = httpx.MockTransport(lambda request: httpx.Response(200, content=b"\xff\xd8 not a pdf", headers={"content-type": "image/jpeg"}))
    with pytest.raises(NativeUnavailable):
        DeepDocClient(settings, transport=lying).select_pages(path, 12, 24)


def test_paddleocr_task_uploads_only_its_twelve_pages_and_keeps_document_page_numbers(tmp_path, monkeypatch):
    """A 30-page PDF split into 12-page tasks: the second task sends pages 13-24 only, and is billed for 12 pages."""
    import json
    from types import SimpleNamespace

    import httpx

    from common.settings import LlmSettings
    from deepdoc import pdf_service
    from rag.llm import resolve_provider
    from rag.llm.ocr_model import build_ocr
    from rag.parsers import deepdoc_client, pdf

    content = _pdf(30)
    path = tmp_path / "source.pdf"
    path.write_bytes(content)
    sizes = {str(i + 1): [600 + i, 400] for i in range(30)}
    monkeypatch.setattr(deepdoc_client.DeepDocClient, "document_info", lambda self, p, **kw: {"schema_version": 1, "pages_total": 30, "page_sizes": sizes})
    monkeypatch.setattr(deepdoc_client.DeepDocClient, "select_pages",
                        lambda self, p, start, end: pdf_service.process("pages", p.read_bytes(), {"start": start, "end": end}, None))
    uploads: list[bytes] = []

    def provider(request):
        if request.method == "POST":
            body = request.read()
            uploads.append(body[body.index(b"%PDF-"): body.rindex(b"%%EOF") + 5])
            return httpx.Response(200, json={"data": {"jobId": "job-1"}})
        if request.url.path == "/api/v2/ocr/jobs/job-1":
            return httpx.Response(200, json={"data": {"state": "done", "resultUrl": {"jsonUrl": "https://results.example.test/r.jsonl"}}})
        pages = [{"prunedResult": {"width": 600 + i, "height": 400, "parsing_res_list": [
            {"block_label": "text", "block_content": f"page text {i}", "block_bbox": [10, 10, 100, 40], "block_order": 1}]}} for i in range(len(_page_widths(uploads[-1])))]
        return httpx.Response(200, content=json.dumps({"result": {"layoutParsingResults": pages}}).encode())

    driver = build_ocr(resolve_provider("paddleocr"), "PP-StructureV3", "k" * 24, None, llm_settings=LlmSettings(), allow_private=False,
                       transport=httpx.MockTransport(provider), resolve=lambda host, port: ["93.184.216.34"])
    results = []

    def ocr(data, page_sizes, selected):
        result = driver.parse_pdf(data, page_sizes, selected)
        results.append(result)
        return result.blocks

    settings = SimpleNamespace(deepdoc=SimpleNamespace(url="http://deepdoc:9390", api_token="t" * 32, timeout_seconds=5))
    blocks = list(pdf.parse(SourceFile(path, "pdf", len(content)), ParseReport(), page_range=(12, 24), settings=settings,
                            parser_config={"layout_recognize": "paddleocr"}, ocr=ocr))
    assert len(uploads) == 1 and _page_widths(uploads[0]) == [600 + i for i in range(12, 24)]
    assert results[0].pages == 12
    assert [b.boxes[0].page for b in blocks] == list(range(13, 25))
    assert [b.text for b in blocks] == [f"page text {i}" for i in range(12)]
    assert all(set(b.page_sizes) == {b.boxes[0].page} and b.page_sizes[b.boxes[0].page] == (599.0 + b.boxes[0].page, 400.0) for b in blocks)


# ---------------------------------------------------------------- WR-01: General chunker keeps image-only blocks


def test_general_chunker_keeps_an_image_only_block_between_text_blocks():
    from rag.chunking.naive import NaiveConfig, chunk
    from rag.parsers.types import PageBox, ParsedBlock

    figure = PageBox(1, 20, 100, 180, 200)
    blocks = [ParsedBlock("Harbor wall is 52 metres."), ParsedBlock("", boxes=(figure,), page_sizes={1: (200.0, 300.0)}, image_ids=("img123",)),
              ParsedBlock("Owner 73 keeps the light.")]
    made = list(chunk(blocks, NaiveConfig(chunk_token_num=512)))
    assert len(made) == 1 and made[0].image_ids == ("img123",) and figure in made[0].positions


def test_general_chunker_attaches_a_trailing_image_only_block_to_the_last_chunk():
    from rag.chunking.naive import NaiveConfig, chunk
    from rag.parsers.types import ParsedBlock

    blocks = [ParsedBlock("alpha beta gamma delta.\n" * 20), ParsedBlock("", image_ids=("img-last",))]
    made = list(chunk(blocks, NaiveConfig(chunk_token_num=16, delimiter="\n")))
    assert len(made) > 1 and made[-1].image_ids == ("img-last",)
    assert all(c.image_ids == () for c in made[:-1]) and [c.index for c in made] == list(range(len(made)))


# ---------------------------------------------------------------- WR-05: Markdown line numbers count only "\n"


@pytest.mark.parametrize("separator", ["\f", "\v", "\x1c", "\x85", "\u2028", "\u2029"])
def test_markdown_line_ranges_do_not_drift_on_other_line_separators(tmp_path, separator):
    from rag.parsers import markdown

    path = tmp_path / "notes.md"
    path.write_text(f"Intro line{separator}still line one\n\n# Heading\n\nTarget fact\n", encoding="utf-8")
    blocks = list(markdown.parse(SourceFile(path, "md", path.stat().st_size), ParseReport()))
    by_text = {b.text.strip(): b.line_range for b in blocks}
    assert by_text["# Heading"] == (3, 3) and by_text["Target fact"] == (5, 5) and len(blocks) == 3


# ---------------------------------------------------------------- WR-06: comparison signs in a caption are not markup


@pytest.mark.parametrize("caption", ["Revenue < budget and cost > plan", "x<5 and y>3 in 2024", "Arrow -> next step, 3 < 4"])
def test_figure_caption_with_comparison_signs_is_kept_literally(caption):
    from rag.parsers.assets import ParsedAsset
    from rag.parsers.backends.figure import caption_figures, caption_office_figures
    from rag.parsers.types import PageBox, ParsedBlock

    image = ParsedAsset.from_png(b"\x89PNG\r\n\x1a\nfixture", width=4, height=4, page=1)
    figure = ParsedBlock("", boxes=(PageBox(1, 0, 0, 1, 1),), layout_label="Figure", assets=(image,))
    assert caption_figures([figure], lambda *_: caption, lambda: None)[0].text == caption
    office = caption_office_figures([ParsedBlock("Slide", assets=(replace_page(image),))], lambda *_: caption, lambda: None)
    assert office[0].text == f"Slide\n{caption}"


def replace_page(asset):
    from dataclasses import replace

    return replace(asset, page=None)


@pytest.mark.parametrize("caption", ["<p>Harbor light 52</p>", "Harbor <b>light</b>", "<script>alert(1)</script>", "<img src=x onerror=y>", "<br/>",
                                     "<svg/onload=alert(1)>", '<img src="<" onerror=alert(1)>'])
def test_figure_caption_with_real_markup_is_still_refused(caption):
    from rag.parsers.assets import ParsedAsset
    from rag.parsers.backends.figure import caption_figures
    from rag.parsers.errors import NoReadableText
    from rag.parsers.types import PageBox, ParsedBlock

    image = ParsedAsset.from_png(b"\x89PNG\r\n\x1a\nfixture", width=4, height=4, page=1)
    with pytest.raises(NoReadableText):
        caption_figures([ParsedBlock("", boxes=(PageBox(1, 0, 0, 1, 1),), layout_label="Figure", assets=(image,))], lambda *_: caption, lambda: None)


# ---------------------------------------------------------------- WR-09: enrichment past the chunk cap is skipped, not fatal


def test_enrichment_over_the_chunk_cap_is_skipped_with_a_progress_note_and_no_model_call(monkeypatch):
    from types import SimpleNamespace

    from rag.svr import pipeline
    from rag.svr.enrichment import MAX_ENRICHED_CHUNKS

    notes = []
    monkeypatch.setattr(pipeline.task_service, "set_progress", lambda task_id, progress, message: notes.append(message))
    ctx = SimpleNamespace(task_id="t" * 32)
    assert pipeline._within_enrichment_cap(ctx, MAX_ENRICHED_CHUNKS, "keywords and questions") is True
    assert notes == []
    assert pipeline._within_enrichment_cap(ctx, MAX_ENRICHED_CHUNKS + 1, "keywords and questions") is False
    assert notes and "keywords and questions" in notes[0] and str(MAX_ENRICHED_CHUNKS) in notes[0]


def test_pipeline_uses_the_enrichment_cap_helper_instead_of_failing_the_task():
    import inspect

    from rag.svr import pipeline

    source = inspect.getsource(pipeline.run_pipeline)
    assert source.count("_within_enrichment_cap(") == 3
    assert "len(chunks) > MAX_ENRICHED_CHUNKS" not in source


# ---------------------------------------------------------------- WR-08: long recipient and attachment lists


def test_email_with_many_recipients_and_attachments_still_chunks_within_budget():
    from rag.chunking.email import EmailConfig, chunk
    from rag.nlp.token_count import count_tokens
    from rag.parsers.email_types import EmailEnvelope, IgnoredAttachment
    from rag.parsers.types import ParsedBlock

    recipients = tuple(f"member.number{i}@lists.example.test" for i in range(64))
    attachments = tuple(IgnoredAttachment(f"scan-{i:03d}-quarterly-report.pdf", "application/pdf", f"1.{i}") for i in range(40))
    envelope = EmailEnvelope("owner@example.test", recipients, "Harbor wall survey", "Mon, 21 Dec 2026 10:00:00 +0000", "<id@example.test>", "1", attachments)
    body = "The harbor wall is 52 metres long and owner 73 keeps the light. " * 20
    made = list(chunk([ParsedBlock(body, email=envelope)], EmailConfig(chunk_token_num=512)))
    assert made and all(c.token_num <= 512 for c in made)
    text = made[0].text
    assert "member.number0@lists.example.test" in text and "member.number63@lists.example.test" not in text and "(+59 more)" in text
    assert "scan-000-quarterly-report.pdf" in text and "35 more ignored attachments" in text
    assert count_tokens(envelope.prefix()) <= 512 // 2
    assert "52 metres" in "".join(c.text for c in made)


# ---------------------------------------------------------------- WR-04: Table method splits by text size instead of rejecting


def _notes_sheet(path, rows: int, columns: int, width: int, *, long_cell: int = 0) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Notes"
    ws.append([f"Column {c}" for c in range(columns)])
    for r in range(rows):
        ws.append([(f"r{r}c{c} " + "harbor note text " * 8)[:width] for c in range(columns)])
    if long_cell:
        ws.cell(2, 1).value = "x" * long_cell
    wb.save(path)


def test_table_method_splits_an_ordinary_wide_text_sheet_into_several_tables(tmp_path):
    from rag.parsers.tables import MAX_TABLE_TEXT

    path = tmp_path / "notes.xlsx"
    _notes_sheet(path, 300, 8, 45)
    blocks = _tables(path)
    assert len(blocks) > 1
    assert all(sum(len(c.text) for c in b.table.cells) <= MAX_TABLE_TEXT for b in blocks)
    assert all(any(c.header and c.text == "Column 0" for c in b.table.cells) for b in blocks)  # the header repeats in each window
    body = [c.text for b in blocks for c in b.table.cells if not c.header and c.column == 0]
    assert body == [(f"r{r}c0 " + "harbor note text " * 8)[:45] for r in range(300)]
    ranges = [b.line_range for b in blocks]
    assert ranges[0][0] == 2 and ranges[-1][1] == 301 and all(a[1] + 1 == b[0] for a, b in zip(ranges, ranges[1:]))


def test_table_method_cell_over_the_cell_limit_is_too_large_not_damaged(tmp_path):
    path = tmp_path / "long-cell.xlsx"
    _notes_sheet(path, 3, 2, 10, long_cell=5000)
    with pytest.raises(FileTooLarge):
        _tables(path)


def test_pptx_table_over_the_cell_or_table_text_limit_is_too_large_not_damaged(tmp_path):
    import pptx
    from pptx.util import Inches

    from rag.parsers import pptx as pptx_parser

    path = tmp_path / "deck.pptx"
    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(1), Inches(4), Inches(2)).table
    table.cell(0, 0).text, table.cell(0, 1).text, table.cell(1, 0).text, table.cell(1, 1).text = "Site", "Notes", "Harbor", "x" * 5000
    deck.save(path)
    with pytest.raises(FileTooLarge):
        list(pptx_parser.parse(SourceFile(path, "pptx", path.stat().st_size), ParseReport()))


# ---------------------------------------------------------------- WR-07: total deadline for operator PDF backends


class _Clock:
    def __init__(self, step: float) -> None:
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def _trickle(sent: list[int], body: bytes):
    for _ in range(1000):
        sent.append(1)
        yield b" "
    yield body


@pytest.mark.parametrize("helper", ["request_json", "request_attachment"])
def test_operator_backend_trickling_response_stops_at_the_total_deadline(monkeypatch, helper):
    import httpx

    from rag.parsers import backend_registry

    monkeypatch.setattr(backend_registry.time, "monotonic", _Clock(5.0))
    monkeypatch.setattr(backend_registry.time, "sleep", lambda seconds: None)
    sent: list[int] = []
    media = "application/json" if helper == "request_json" else "application/zip"
    transport = httpx.MockTransport(lambda request: httpx.Response(200, headers={"content-type": media}, content=_trickle(sent, b"{}")))
    endpoint = backend_registry.BackendEndpoint("http://docling:5001", "1.0")
    call = getattr(backend_registry, helper)
    fields = {"request_id": "r" * 32} if helper == "request_attachment" else {}
    with pytest.raises(backend_registry.BackendUnavailable):
        call(endpoint, "/v1/convert/file", b"%PDF-1.4\n", fields, transport=transport)
    assert 0 < len(sent) < 1000, "the trickle was read past the total deadline"


def _no_tables_built(monkeypatch):
    from rag.parsers import tables

    def refuse(*args, **kwargs):
        raise AssertionError("a table block was built before the output bound was checked")

    monkeypatch.setattr(tables, "Table", refuse)


def test_table_method_refuses_a_header_that_would_shrink_windows_before_building_blocks(tmp_path, monkeypatch):
    import openpyxl

    path = tmp_path / "huge-header.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([f"H{c}" + "h" * 4093 for c in range(16)])  # about 65,500 characters of header
    for r in range(3000):
        ws.append(["x"] + [None] * 15)
    wb.save(path)
    _no_tables_built(monkeypatch)
    with pytest.raises(FileTooLarge):
        _tables(path)


def test_table_method_bounds_total_output_including_repeated_headers_in_utf8_bytes(tmp_path, monkeypatch):
    from rag.parsers import xlsx
    from rag.parsers.types import ParseLimits

    path = tmp_path / "repeated-header.xlsx"
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["é" * 2000 for _ in range(4)])  # 8,000 characters, 16,000 UTF-8 bytes, under the header share
    for r in range(2000):
        ws.append([str(r), "a", "b", "c"])
    wb.save(path)
    # 2,000 rows in 255-row windows repeat the header 8 times: about 128 KB of output from a 16 KB header.
    _no_tables_built(monkeypatch)
    with pytest.raises(FileTooLarge):
        list(xlsx.parse(SourceFile(path, "xlsx", path.stat().st_size), ParseReport(), structured_tables=True, limits=ParseLimits(max_text_bytes=100_000)))


def test_table_method_ordinary_sheet_has_every_row_exactly_once(tmp_path):
    path = tmp_path / "notes.xlsx"
    _notes_sheet(path, 300, 8, 45)
    blocks = _tables(path)
    rows = [c.text for b in blocks for c in b.table.cells if not c.header and c.column == 0]
    assert len(rows) == 300 and len(set(rows)) == 300


@pytest.mark.parametrize("helper", ["request_json", "request_attachment"])
def test_operator_backend_asks_for_identity_and_refuses_compressed_bodies(helper):
    import gzip

    import httpx

    from rag.parsers import backend_registry

    seen = []
    media = "application/json" if helper == "request_json" else "application/zip"

    def service(request):
        seen.append(request.headers.get("accept-encoding"))
        return httpx.Response(200, headers={"content-type": media, "content-encoding": "gzip"}, content=gzip.compress(b"{}"))

    endpoint = backend_registry.BackendEndpoint("http://docling:5001", "1.0")
    fields = {"request_id": "r" * 32} if helper == "request_attachment" else {}
    with pytest.raises(backend_registry.BackendUnavailable):
        getattr(backend_registry, helper)(endpoint, "/v1/convert/file", b"%PDF-1.4\n", fields, transport=httpx.MockTransport(service))
    assert seen == ["identity"]


def test_operator_backend_size_cap_counts_raw_network_bytes(monkeypatch):
    import httpx

    from rag.parsers import backend_registry

    sent: list[int] = []

    def body():
        for _ in range(64):
            sent.append(1)
            yield b" " * (1024 * 1024)

    transport = httpx.MockTransport(lambda request: httpx.Response(200, headers={"content-type": "application/json"}, content=body()))
    with pytest.raises(backend_registry.BackendUnavailable):
        backend_registry.request_json(backend_registry.BackendEndpoint("http://docling:5001", "1.0"), "/v1/convert/file", b"%PDF-1.4\n", {},
                                      transport=transport)
    assert len(sent) <= 34


def _tall_header_sheet(path, depth: int, rows: int) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Tall"
    ws.cell(1, 1).value, ws.cell(1, 2).value = "Header", "Second"
    for r in range(depth + 1, depth + rows + 1):
        ws.cell(r, 1).value, ws.cell(r, 2).value = str(r), "v"
    buffer = io.BytesIO()
    wb.save(buffer)
    with zipfile.ZipFile(buffer) as src, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "xl/worksheets/sheet1.xml":
                data = data.replace(b"</sheetData>", b"</sheetData>" + _merges(f"A1:A{depth}").encode(), 1)
            dst.writestr(info, data)


def test_table_method_refuses_a_tall_merged_header_that_would_leave_few_data_rows(tmp_path, monkeypatch):
    path = tmp_path / "tall.xlsx"
    _tall_header_sheet(path, 200, 50)  # two columns: 256-row windows, a 200-row header leaves 56 data rows per table
    _no_tables_built(monkeypatch)
    with pytest.raises(FileTooLarge):
        _tables(path)


def test_table_method_counts_repeated_header_cells_across_windows_against_the_cell_cap(tmp_path, monkeypatch):
    from rag.parsers import xlsx
    from rag.parsers.types import ParseLimits

    path = tmp_path / "tall-ok-depth.xlsx"
    _tall_header_sheet(path, 128, 6000)  # depth 128 is allowed; 47 windows each repeat 128 nearly empty header rows
    _no_tables_built(monkeypatch)
    with pytest.raises(FileTooLarge):  # source cells ~12,128 fit 20,000; emitted cells ~24,000 do not
        list(xlsx.parse(SourceFile(path, "xlsx", path.stat().st_size), ParseReport(), structured_tables=True, limits=ParseLimits(xlsx_max_cells=20_000)))


def test_window_charge_includes_the_sheet_title_in_utf8_bytes_and_every_cell():
    from rag.parsers.xlsx import _WindowBudget

    budget = _WindowBudget(max_cells=10, max_text_bytes=100)
    budget.charge("Ü" * 31, columns=2, header_rows=1, header_bytes=10, rows=2, row_bytes=10)
    assert (budget.bytes, budget.cells) == (62 + 1 + 10 + 10, 6)
    with pytest.raises(FileTooLarge):
        budget.charge("Ü" * 31, columns=2, header_rows=1, header_bytes=10, rows=2, row_bytes=10)
    with pytest.raises(FileTooLarge):
        _WindowBudget(max_cells=5, max_text_bytes=10**6).charge("t", columns=2, header_rows=1, header_bytes=0, rows=2, row_bytes=0)
