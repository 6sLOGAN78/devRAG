"""Exercise the DeepDoc executor's PDF parsing with local provider fixtures."""

import io
import json
import zipfile

import httpx
import pytest

from rag.parsers.backend_registry import run_selected
from rag.parsers.backends import somark, tcadp
from test.helpers.pdf_files import text_pdf

pytestmark = pytest.mark.integration


def test_deepdoc_keeps_somark_page_geometry_and_disjoint_selection(monkeypatch):
    monkeypatch.setenv("PDF_BACKEND_SOMARK_URL", "https://fixture.example")
    monkeypatch.setenv("PDF_BACKEND_SOMARK_VERSION", "v1")
    monkeypatch.setenv("PDF_BACKEND_SOMARK_TOKEN", "fixture-key")
    calls = []

    def provider(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/async"):
            return httpx.Response(200, json={"code": 0, "data": {"task_id": "fixture-task"}})
        pages = [
            {"page_num": page, "page_size": {"w": 612, "h": 792}, "blocks": [
                {"type": "text", "content": content, "bbox": [30, 100, 120, 130]},
            ]}
            for page, content in enumerate(["Lighthouse 52", "Do not include", "Owner 73"])
        ]
        return httpx.Response(200, json={"code": 0, "data": {"task_id": "fixture-task", "status": "success", "result": {"outputs": {"json": {"pages": pages}}}}})

    parse = somark.parse

    def through_fixture(*args, **kwargs):
        return parse(*args, **kwargs, transport=httpx.MockTransport(provider))

    monkeypatch.setattr(somark, "parse", through_fixture)
    pdf = text_pdf([["Lighthouse 52"], ["Do not include"], ["Owner 73"]])
    data = run_selected("somark", pdf, {"backend": "somark", "layout": True, "ranges": [[1, 1], [3, 3]]})
    assert calls == ["/api/v1/parse/async", "/api/v1/parse/async_check"]
    assert data["report"] == {"pages_total": 2, "pages_without_text": 0, "layout_backend": "somark", "layout_regions": 2}
    assert [(item["text"], item["boxes"][0]["page"]) for item in data["blocks"]] == [("Lighthouse 52", 1), ("Owner 73", 3)]


def test_deepdoc_keeps_tencent_page_provenance_without_coordinates(monkeypatch):
    monkeypatch.setenv("PDF_BACKEND_TCADP_URL", "https://fixture.example")
    monkeypatch.setenv("PDF_BACKEND_TCADP_VERSION", "2024-05-22")
    monkeypatch.setenv("PDF_BACKEND_TCADP_REGION", "ap-jakarta")
    monkeypatch.setenv("PDF_BACKEND_TCADP_SECRET_ID", "fixture-id")
    monkeypatch.setenv("PDF_BACKEND_TCADP_TOKEN", "fixture-key")
    marker = None

    def provider(request):
        nonlocal marker
        if request.method == "POST":
            marker = json.loads(request.content)["Config"]["PageFormat"].replace("{{p}}", "1")
            event = {"TaskId": "fixture-task", "ResponseType": "TASK_RSP", "FailedPages": [],
                     "DocumentRecognizeResultUrl": "https://fixture.cos.ap-jakarta.myqcloud.com/result.zip"}
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=f"data: {json.dumps(event)}\n\n")
        assert request.method == "GET" and marker and "authorization" not in request.headers
        result = io.BytesIO()
        with zipfile.ZipFile(result, "w") as archive:
            archive.writestr("result.md", f"{marker}\nLighthouse 52")
        return httpx.Response(200, content=result.getvalue())

    parse = tcadp.parse

    def through_fixture(*args, **kwargs):
        return parse(*args, **kwargs, transport=httpx.MockTransport(provider), resolve=lambda *_: ["8.8.8.8"])

    monkeypatch.setattr(tcadp, "parse", through_fixture)
    data = run_selected("tcadp", text_pdf([["Lighthouse 52"]]), {"backend": "tcadp", "layout": True})
    assert data["report"] == {"pages_total": 1, "pages_without_text": 0, "layout_backend": "tcadp", "layout_regions": 0}
    assert [(block["text"], block["boxes"], set(block["page_sizes"])) for block in data["blocks"]] == [("Lighthouse 52", (), {1})]
