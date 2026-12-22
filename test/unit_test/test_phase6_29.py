from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from common.settings import DeepDocSettings
from rag.parsers.assets import ParsedAsset
from rag.parsers.backends.figure import caption_figures, caption_office_figures
from rag.parsers.deepdoc_client import DeepDocClient
from rag.parsers.errors import NoReadableText
from rag.parsers.types import PageBox, ParsedBlock, ParseReport, SourceFile

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("backend,option", [("opendataloader", '"backend": "opendataloader"'), ("figure", '"figures": true')])
def test_phase29_selectors_reach_their_distinct_deepdoc_paths(tmp_path: Path, backend, option):
    path = tmp_path / "source.pdf"
    path.write_bytes(b"%PDF-1.4\n")

    def service(request):
        assert option.encode() in request.read()
        return httpx.Response(200, json={"schema_version": 1, "blocks": [{
            "text": "Harbor light 52", "kind": "text", "boxes": [], "page_sizes": {"1": [200, 300]},
        }], "report": {"pages_total": 1, "pages_without_text": 0, "layout_backend": backend, "layout_regions": 1}})

    client = DeepDocClient(DeepDocSettings(url="http://deepdoc", api_token="x" * 24), transport=httpx.MockTransport(service))
    report = ParseReport()
    blocks = client.parse(SourceFile(path, "pdf", 9), report, page_range=None, limits=None, parser_config={"layout_recognize": backend})
    assert [block.text for block in blocks] == ["Harbor light 52"]
    assert report.layout_backend == backend


def test_figure_caption_receives_pixels_and_nearby_text_once_and_keeps_source_boxes():
    image = ParsedAsset.from_png(b"\x89PNG\r\n\x1a\nfixture", width=4, height=4, page=1)
    box = PageBox(1, 20, 30, 60, 70)
    repeated = PageBox(1, 20, 90, 60, 130)
    sizes = {1: (200, 300)}
    first = ParsedBlock("", boxes=(box,), layout_label="Figure", page_sizes=sizes, assets=(image,))
    blocks = [
        ParsedBlock("Harbor map", boxes=(PageBox(1, 20, 20, 60, 29),), page_sizes=sizes),
        ParsedBlock("Different page", boxes=(PageBox(2, 20, 20, 60, 29),)),
        first, replace(first, boxes=(repeated,)),
    ]
    calls = []

    def describe(pixels, context):
        calls.append((pixels, context))
        return "Harbor light 52"

    result = caption_figures(blocks, describe, lambda: None)
    assert calls == [(image.content, "Harbor map")]
    assert [(block.text, block.boxes, block.assets[0].caption) for block in result[2:]] == [
        ("Harbor light 52", (box,), "Harbor light 52"), ("Harbor light 52", (repeated,), "Harbor light 52"),
    ]


def test_figure_mode_refuses_markup_instead_of_indexing_it():
    image = ParsedAsset.from_png(b"\x89PNG\r\n\x1a\nfixture", width=4, height=4, page=1)
    block = ParsedBlock("", boxes=(PageBox(1, 0, 0, 1, 1),), layout_label="Figure", assets=(image,))
    with pytest.raises(NoReadableText):
        caption_figures([block], lambda *_: "<p>Harbor light 52</p>", lambda: None)


def test_office_captions_preserve_paragraphs_and_deduplicate_per_document():
    image = ParsedAsset.from_png(b"\x89PNG\r\n\x1a\nfixture", width=4, height=4)
    blocks = [ParsedBlock("Original paragraph", assets=(image, image)), ParsedBlock("Original slide", "slide", assets=(image,))]
    calls = []

    def describe(content, context):
        calls.append((content, context))
        return "Lighthouse 52 metres"

    output = caption_office_figures(blocks, describe, lambda: None)
    assert calls == [(image.content, "Original paragraph")]
    assert [block.text for block in output] == ["Original paragraph\nLighthouse 52 metres", "Original slide\nLighthouse 52 metres"]
    assert all(asset.caption == "Lighthouse 52 metres" for block in output for asset in block.assets)
    with pytest.raises(NoReadableText):
        caption_office_figures(blocks, lambda *_: "<script>invalid</script>", lambda: None)
