"""DeepDoc runtime and OpenDataLoader adapter integration with local source PDFs."""

import base64
import hashlib
import io
import json

import httpx
import pytest
from PIL import Image

from deepdoc.pdf_service import process
from rag.parsers.assets import decode_asset
from rag.parsers.backend_registry import run_selected
from rag.parsers.backends import opendataloader
from rag.parsers.backends.figure import caption_figures
from rag.parsers.types import PageBox, ParsedBlock
from test.helpers.pdf_files import text_pdf

pytestmark = pytest.mark.integration


def test_opendataloader_recorded_hybrid_response_preserves_table_and_source(monkeypatch, repo_root):
    fixtures = repo_root / "test/fixtures/phase6"
    note = json.loads((fixtures / "opendataloader-real-annotation.json").read_text())
    pdf = (fixtures / "docling-real-original.pdf").read_bytes()
    response = (fixtures / "opendataloader-real-response.json").read_bytes()
    assert note["version"] == opendataloader.VERSION == "2.6.0"
    assert hashlib.sha256(pdf).hexdigest() == note["source_sha256"]
    assert hashlib.sha256(response).hexdigest() == note["response_sha256"]
    monkeypatch.setenv("PDF_BACKEND_OPENDATALOADER_URL", "http://fixture.example")
    monkeypatch.setenv("PDF_BACKEND_OPENDATALOADER_VERSION", note["version"])

    def replay(request):
        assert request.method == "POST" and request.url.path == "/v1/convert/file"
        assert b'name="files"' in request.content and pdf in request.content
        assert b'name="page_ranges"\r\n\r\n1-1\r\n' in request.content
        return httpx.Response(200, content=response, headers={"content-type": "application/json"})

    parse = opendataloader.parse

    def through_fixture(*args, **kwargs):
        return parse(*args, **kwargs, transport=httpx.MockTransport(replay))

    monkeypatch.setattr(opendataloader, "parse", through_fixture)
    result = run_selected("opendataloader", pdf, {"backend": "opendataloader", "layout": True})
    assert result["report"]["layout_backend"] == "opendataloader"
    heading, paragraph, table = result["blocks"]
    assert heading["text"] == "Lighthouse 52"
    assert paragraph["text"] == "One-page source with a ruled ownership table."
    assert table["kind"] == "table"
    assert table["text"].splitlines() == ["Field", "Value", "Owner", "73", "Height", "52", "Status", "Ready"]
    for block in result["blocks"]:
        assert block["boxes"]
        for box in block["boxes"]:
            assert box["page"] == 1
            assert 0 <= box["x0"] < box["x1"] <= 600
            assert 0 <= box["top"] < box["bottom"] <= 400
    box = table["boxes"][0]
    assert [box[key] for key in ("x0", "top", "x1", "bottom")] == pytest.approx([60, 110, 540, 300], abs=3)


def test_opendataloader_reads_nested_page_provenance_and_normalizes_inline_png(monkeypatch):
    monkeypatch.setenv("PDF_BACKEND_OPENDATALOADER_URL", "http://fixture.example")
    monkeypatch.setenv("PDF_BACKEND_OPENDATALOADER_VERSION", opendataloader.VERSION)
    buffer = io.BytesIO()
    Image.new("RGB", (20, 14), "white").save(buffer, "PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode()

    def fixture(request):
        assert request.url.path == "/v1/convert/file"
        assert b'name="page_ranges"\r\n\r\n2-2' in request.read()
        prov = [{"page_no": 2, "bbox": {"l": 10, "t": 45, "r": 80, "b": 75, "coord_origin": "TOPLEFT"}}]
        return httpx.Response(200, json={"status": "success", "failed_pages": [], "document": {"json_content": {
            "pages": {"2": {}}, "body": {"children": [{"$ref": "#/groups/0"}]},
            "groups": [{"children": [{"$ref": "#/texts/0"}, {"$ref": "#/pictures/0"}]}],
            "texts": [{"text": "Owner 73", "prov": prov}], "pictures": [{"image": {"uri": "data:image/png;base64," + encoded}, "prov": prov}],
        }}})

    parse = opendataloader.parse

    def through_fixture(*args, **kwargs):
        return parse(*args, **kwargs, transport=httpx.MockTransport(fixture))

    monkeypatch.setattr(opendataloader, "parse", through_fixture)
    pdf = text_pdf([["First page"], ["Owner 73"]])
    result = run_selected("opendataloader", pdf, {"backend": "opendataloader", "layout": True, "start": 1, "end": 2})
    text, figure = result["blocks"]
    assert text["text"] == "Owner 73" and text["boxes"][0]["page"] == 2
    assert figure["assets"][0]["page"] == 2 and figure["assets"][0]["mime_type"] == "image/png"
    assert result["report"]["layout_backend"] == "opendataloader"


def test_figure_caption_links_to_real_extracted_pdf_pixels_and_rectangle(repo_root):
    class FixtureLayout:
        def ocr(self, _):
            return {"spans": []}

        def layout(self, *_):
            return []

        runtime = None

    pdf = (repo_root / "test/fixtures/phase6/figures-mixed.pdf").read_bytes()
    result = process("parse", pdf, {"layout": True, "figures": True, "start": 1, "end": 2}, FixtureLayout())
    assert result["report"]["layout_backend"] == "figure"
    native_figure = next(block for block in result["blocks"] if block["layout_label"] == "Figure")
    asset, = (decode_asset(raw) for raw in native_figure["assets"])
    boxes = tuple(PageBox(**raw) for raw in native_figure["boxes"])
    assert boxes == (PageBox(2, 0, 0, 700, 200),)
    assert asset.page == 2
    input_block = ParsedBlock("", boxes=boxes, page_sizes=native_figure["page_sizes"], layout_label="Figure", assets=(asset,))

    def describe(pixels, _):
        assert pixels == asset.content
        return "A source figure"

    captioned, = caption_figures([input_block], describe, lambda: None)
    assert captioned.text == "A source figure" and captioned.boxes == boxes
    assert captioned.assets[0].sha256 == asset.sha256
