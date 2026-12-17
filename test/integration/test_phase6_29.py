"""DeepDoc runtime and OpenDataLoader adapter integration with local source PDFs."""

import base64
import io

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
