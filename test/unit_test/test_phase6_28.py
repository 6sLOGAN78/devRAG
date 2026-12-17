import io
import json
import zipfile
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import httpx
import pytest

from common.settings import DeepDocSettings
from rag.parsers import pdf
from rag.parsers.backend_registry import BackendEndpoint, BackendUnavailable
from rag.parsers.backends import somark, tcadp
from rag.parsers.backends.cloud import CloudFailure, CloudRequest
from rag.parsers.deepdoc_client import CloudParserFailure, DeepDocClient, NativeUnavailable
from rag.parsers.types import ParseReport, SourceFile

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("name", ["tcadp", "somark"])
def test_cloud_backend_selection_reaches_deepdoc(name, tmp_path):
    path = tmp_path / "source.pdf"
    path.write_bytes(b"%PDF-1.4\n")

    def service(request):
        assert request.url.path == "/v1/parse"
        assert f'"backend": "{name}"'.encode() in request.read()
        return httpx.Response(200, json={
            "schema_version": 1,
            "blocks": [{"text": "Harbor light 52", "kind": "text", "boxes": [], "page_sizes": {"1": [200, 300]}}],
            "report": {"pages_total": 1, "pages_without_text": 0, "layout_backend": name, "layout_regions": 0},
        })

    client = DeepDocClient(DeepDocSettings(url="http://deepdoc", api_token="x" * 24), transport=httpx.MockTransport(service))
    report = ParseReport()
    blocks = client.parse(SourceFile(path, ".pdf", 9), report, page_range=None, limits=None,
                          parser_config={"layout_recognize": name})
    assert [block.text for block in blocks] == ["Harbor light 52"]
    assert report.layout_backend == name


def test_unsupported_backend_does_not_call_deepdoc():
    def unexpected(_):
        pytest.fail("Unsupported backend should fail before an HTTP request")

    client = DeepDocClient(DeepDocSettings(url="http://deepdoc", api_token="x" * 24), transport=httpx.MockTransport(unexpected))
    with pytest.raises(NativeUnavailable):
        client.parse(SourceFile(Path("source.pdf"), ".pdf", 9), ParseReport(), page_range=None, limits=None,
                     parser_config={"layout_recognize": "other"})


@pytest.mark.parametrize("name", ["tcadp", "somark"])
def test_explicit_backend_cannot_fall_back_to_local_pdf(name):
    with pytest.raises(NativeUnavailable):
        pdf.parse(SourceFile(Path("source.pdf"), ".pdf", 9), ParseReport(), parser_config={"layout_recognize": name})


@pytest.mark.parametrize("name", ["tcadp", "somark"])
def test_finished_ledger_keeps_the_cloud_backend(name):
    from rag.svr.progress import _counts_dsl, _summarise

    task = SimpleNamespace(progress=1, retry_count=1, progress_msg=f"[pages] total=1 without_text=0\n[layout] backend={name} regions=0")
    assert _counts_dsl(_summarise([task]), 2)["layout_backend"] == name


SIZES = {1: (200, 300), 2: (200, 300)}
PDF = b"%PDF-1.4\n"
TENCENT = BackendEndpoint("https://lkeap.example.com", tcadp.VERSION, "fixture-key")
SOMARK = BackendEndpoint("https://somark.example.com", somark.VERSION, "fixture-key")
RESULT_URL = "https://fixture.cos.ap-jakarta.myqcloud.com/result.zip?fixture=query"


def _archive(markdown):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        archive.writestr("report.md", markdown)
    return result.getvalue()


def _events(url):
    progress = {"TaskId": "fixture-job", "ResponseType": "PROGRESS", "Progress": "30"}
    result = {"TaskId": "fixture-job", "ResponseType": "TASK_RSP", "DocumentRecognizeResultUrl": url, "FailedPages": []}
    return f"data: {json.dumps(progress)}\r\n\r\ndata: {json.dumps(result)}\r\n\r\n".encode()


def test_tencent_submits_signed_pdf_once_and_downloads_without_credentials():
    calls = []
    page_format = None

    def service(request):
        nonlocal page_format
        calls.append(request.method)
        if request.method == "POST":
            assert request.headers["X-TC-Version"] == tcadp.VERSION
            assert request.headers["X-TC-Region"] == "ap-jakarta"
            auth = request.headers["Authorization"]
            assert auth.startswith("TC3-HMAC-SHA256 Credential=fixture-id/")
            assert "fixture-key" not in auth
            payload = json.loads(request.content)
            assert payload["FileType"] == "PDF" and "FileUrl" not in payload
            page_format = payload["Config"]["PageFormat"]
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=_events(RESULT_URL))
        assert "authorization" not in request.headers and "x-tc-action" not in request.headers
        assert str(request.url) == RESULT_URL
        first, second = (page_format.replace("{{p}}", str(page)) for page in (1, 2))
        return httpx.Response(200, content=_archive(f"{first}\nHarbor light 52\n{second}\nOwner 73\n"))

    blocks = tcadp.parse(PDF, TENCENT, SIZES, {2}, request=CloudRequest(10, None), region="ap-jakarta", identifier="fixture-id",
                         transport=httpx.MockTransport(service), resolve=lambda *_: ["8.8.8.8"])
    assert calls == ["POST", "GET"]
    assert [(block.text, block.boxes, block.page_sizes) for block in blocks] == [("Owner 73", (), {2: SIZES[2]})]


@pytest.mark.parametrize("url,addresses", [("https://unlisted.example.com/result.zip", ["8.8.8.8"]), (RESULT_URL, ["10.0.0.2"])])
def test_tencent_rejects_unapproved_result_destination_before_request(url, addresses):
    def service(request):
        assert request.method == "POST"
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=_events(url))

    with pytest.raises(BackendUnavailable):
        tcadp.parse(PDF, TENCENT, SIZES, {1}, request=CloudRequest(10, None), region="ap-jakarta", identifier="fixture-id",
                    transport=httpx.MockTransport(service), resolve=lambda *_: addresses)


def test_tencent_rejects_truncated_event_and_redirect():
    with pytest.raises(BackendUnavailable):
        tcadp._result_link(tcadp._events(iter([b'data: {"TaskId": "fixture-job"}\n'])))

    def redirect(request):
        assert request.url.host == "lkeap.example.com"
        return httpx.Response(302, headers={"Location": "https://unexpected.example.com"})

    with pytest.raises(BackendUnavailable):
        tcadp.parse(PDF, TENCENT, SIZES, {1}, request=CloudRequest(10, None), region="ap-jakarta", identifier="fixture-id",
                    transport=httpx.MockTransport(redirect))


def _somark_answer():
    first = {"page_num": 0, "page_size": {"w": 1000, "h": 1500}, "blocks": [
        {"idx": 1, "type": "title", "title_level": 2, "bbox": [100, 200, 300, 250], "content": "Harbor light 52", "format": "text"},
    ]}
    second = {"page_num": 1, "page_size": {"w": 1000, "h": 1500}, "blocks": []}
    return {"task_id": "fixture-job", "status": "success", "result": {"outputs": {"json": {"pages": [first, second]}}}}


def test_somark_polls_pinned_task_and_normalizes_pdf_coordinates():
    calls = []

    def service(request):
        calls.append(request.url.path)
        assert request.method == "POST" and b"fixture-key" in request.read()
        if request.url.path.endswith("/async"):
            assert PDF in request.content and b'filename="source.pdf"' in request.content
            return httpx.Response(200, json={"code": 0, "data": {"task_id": "fixture-job"}})
        assert b"fixture-job" in request.content
        return httpx.Response(200, json={"code": 0, "data": _somark_answer()})

    blocks = somark.parse(PDF, SOMARK, SIZES, {1}, request=CloudRequest(10, None), transport=httpx.MockTransport(service))
    assert calls == ["/api/v1/parse/async", "/api/v1/parse/async_check"]
    assert [(block.text, block.kind, block.heading_level) for block in blocks] == [("Harbor light 52", "heading", 2)]
    box, = blocks[0].boxes
    assert (box.page, box.x0, box.top, box.x1, box.bottom) == pytest.approx((1, 20, 40, 60, 50))


def test_somark_cancels_before_another_poll():
    stopped = Event()
    calls = []

    def service(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/async"):
            return httpx.Response(200, json={"code": 0, "data": {"task_id": "fixture-job"}})
        stopped.set()
        return httpx.Response(200, json={"code": 0, "data": {"task_id": "fixture-job", "status": "pending"}})

    with pytest.raises(CloudFailure, match="backend_cancelled"):
        somark.parse(PDF, SOMARK, SIZES, {1}, request=CloudRequest(10, stopped), transport=httpx.MockTransport(service))
    assert calls == ["/api/v1/parse/async", "/api/v1/parse/async_check"]


def test_somark_auth_failure_omits_provider_body():
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"code": 1107, "message": "echoed fixture-key"}))
    with pytest.raises(CloudFailure, match="^backend_forbidden$"):
        somark.parse(PDF, SOMARK, SIZES, {1}, request=CloudRequest(10, None), transport=transport)


@pytest.mark.parametrize("status,error,code", [(502, "backend_forbidden", "cloud_parser_forbidden"), (504, "backend_timeout", "cloud_parser_timeout")])
def test_deepdoc_preserves_typed_cloud_errors(tmp_path, status, error, code):
    path = tmp_path / "source.pdf"
    path.write_bytes(PDF)
    transport = httpx.MockTransport(lambda _: httpx.Response(status, json={"schema_version": 1, "error": error}))
    client = DeepDocClient(DeepDocSettings(url="http://deepdoc", api_token="x" * 24), transport=transport)
    with pytest.raises(CloudParserFailure) as failure:
        client.parse(SourceFile(path, "pdf", len(PDF)), ParseReport(), page_range=None, limits=None, parser_config={"layout_recognize": "somark"})
    assert failure.value.code == code


def test_cloud_parser_schedules_one_task_for_disjoint_page_ranges(monkeypatch):
    from api.db.services import ingestion_service

    monkeypatch.setattr(ingestion_service, "pdf_page_count", lambda *_, **__: 30)
    doc = SimpleNamespace(id="source", suffix="pdf", location="blob", content_hash="hash", parser_id="naive",
                          parser_config={"pages": [[2, 4], [13, 30]], "layout_recognize": "somark"})
    assert ingestion_service._page_ranges(SimpleNamespace(ingest=SimpleNamespace(task_page_size=12)), object(), doc) == [(0, 30)]


def test_unsupported_cloud_dialect_does_not_send_the_document():
    transport = httpx.MockTransport(lambda _: pytest.fail("Unknown dialect accepted"))
    with pytest.raises(CloudFailure, match="backend_unavailable"):
        somark.parse(PDF, BackendEndpoint(SOMARK.url, "other", SOMARK.token), SIZES, {1}, request=CloudRequest(10, None), transport=transport)
