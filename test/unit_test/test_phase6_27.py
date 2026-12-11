"""OCR model capability, PaddleOCR and Mistral drivers, selection and routing (Plan 06-27). Providers here exist only inside this file."""

import base64
import dataclasses
import json
import logging
from types import SimpleNamespace

import httpx
import pytest

from api.db.services import llm_service, model_defaults_service, provider_service, tenant_model_service
from api.db.services.parser_config import validate_parser_config
from api.db.services.service_errors import ServiceError
from common.model_capabilities import TYPE_BITS, legacy_types, legacy_union, types_for_bits
from common.settings import LlmSettings, get_settings
from rag.llm import PROVIDER_SPECS, UnknownProvider, resolve_provider
from rag.llm.errors import LLMErrorCode, ModelException

pytestmark = pytest.mark.unit


def test_ocr_uses_documented_bit_without_reinterpreting_existing_rows():
    assert TYPE_BITS == {"chat": 1, "embedding": 2, "asr": 4, "vision": 8, "rerank": 16, "ocr": 64}
    assert types_for_bits(1 | 2 | 4 | 8 | 16) == ("chat", "embedding", "asr", "vision", "rerank")
    assert types_for_bits(64) == ("ocr",)
    assert 32 not in TYPE_BITS.values()  # TTS stays reserved.
    assert legacy_types("chat,vision") == ("chat", "vision")
    assert legacy_union("chat,vision", "ocr") == "chat,vision,ocr"


def test_ocr_default_uses_existing_tenant_fields():
    assert tenant_model_service._DEFAULT_FIELDS["ocr"] == ("ocr_id", "tenant_ocr_id")
    assert "ocr" in model_defaults_service.DEFAULT_SLOTS
    assert "ocr" in model_defaults_service.MODEL_TYPES


def test_ocr_model_is_distinct_from_vision_and_asr():
    tenant_model_service._check_models(
        "Mistral", "default", [tenant_model_service.NewModel("mistral-ocr-2505", "ocr", None, 8192)]
    )
    with pytest.raises(ServiceError):
        tenant_model_service._check_models(
            "Mistral", "default", [tenant_model_service.NewModel("mistral-ocr-2505", "vision", None, 8192),
                                    tenant_model_service.NewModel("mistral-ocr-2505", "ocr", None, 8192)]
        )


# ----------------------------------------------------------------------------- PaddleOCR and Mistral (deterministic, in-process providers)


PUBLIC = lambda host, port: ["93.184.216.34"]  # noqa: E731 - a public address, so no DNS is needed
PRIVATE = lambda host, port: ["10.1.2.3"]  # noqa: E731
KEY = "-".join(("ocr", "test", "key", "9f3a1c77"))
PAGE_SIZES = {1: (600.0, 400.0), 2: (600.0, 400.0)}
PDF = b"%PDF-1.4\n%test-only\n"


def _settings(**changes):
    return LlmSettings(max_retries=0, **changes)


def _driver(provider, model, transport, *, base="https://ocr.example.test", allow_private=False, resolve=PUBLIC, clock=None, sleep=None, deny=()):
    from rag.llm.ocr_model import build_ocr

    kwargs = {} if clock is None else {"clock": clock}
    if sleep is not None:
        kwargs["sleep"] = sleep
    return build_ocr(resolve_provider(provider), model, KEY, base, llm_settings=_settings(), allow_private=allow_private, deny_hosts=deny,
                     transport=transport, resolve=resolve, **kwargs)


def _json(body, status=200, headers=None):
    return httpx.Response(status, json=body, headers=headers)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def test_registry_offers_paddleocr_and_mistral_as_ocr_only_providers():
    names = {spec.name: spec for spec in PROVIDER_SPECS}
    assert names["PaddleOCR"].model_types == ("ocr",) and names["Mistral"].model_types == ("ocr",)
    assert names["PaddleOCR"].key == "required" and names["Mistral"].key == "required"
    assert resolve_provider("mistral").name == "Mistral" and resolve_provider("paddleocr").name == "PaddleOCR"
    with pytest.raises(UnknownProvider):
        resolve_provider("mistral-ocr-latest")


def _mistral_page(index, markdown):
    return {"index": index, "markdown": markdown, "images": [], "dimensions": {"dpi": 200, "height": 1100, "width": 1700}}


def test_mistral_posts_pinned_model_and_normalizes_pages_without_inventing_geometry():
    seen = []

    def handler(request):
        seen.append(request)
        return _json({"model": "mistral-ocr-2505", "usage_info": {"pages_processed": 2, "doc_size_bytes": 20},
                      "pages": [_mistral_page(0, "# Lighthouse 52\n\nOwner 73 keeps the light.\n\n![img-0.jpeg](img-0.jpeg)\n\n| Name | Value |\n| --- | --- |\n| Owner | 73 |"),
                                _mistral_page(1, "Second page text")]})

    driver = _driver("Mistral", "mistral-ocr-2505", httpx.MockTransport(handler))
    result = driver.parse_pdf(PDF, PAGE_SIZES, {1, 2})
    assert len(seen) == 1 and seen[0].method == "POST" and seen[0].url.path == "/v1/ocr"
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(seen[0].content)
    assert body["model"] == "mistral-ocr-2505" and body["pages"] == [0, 1] and body["include_image_base64"] is False
    assert body["document"]["type"] == "document_url"
    assert base64.b64decode(body["document"]["document_url"].split(",", 1)[1]) == PDF
    kinds = [(b.kind, b.text, tuple(b.page_sizes)) for b in result.blocks]
    assert kinds[0] == ("heading", "Lighthouse 52", (1,))
    assert ("text", "Owner 73 keeps the light.", (1,)) in kinds
    assert any(kind == "table" and "Owner" in text and "73" in text for kind, text, _ in kinds)
    assert not any("img-0" in text for _, text, _ in kinds)
    assert kinds[-1] == ("text", "Second page text", (2,))
    assert all(b.boxes == () for b in result.blocks)  # Mistral returns no text geometry; none is fabricated
    assert result.pages == 2


@pytest.mark.parametrize("name", ["mistral-ocr-latest", "Mistral-OCR-LATEST", "latest", "bad name", ""])
def test_mistral_refuses_a_floating_or_malformed_model_before_any_request(name):
    from rag.llm.ocr_model import build_ocr

    def handler(request):  # pragma: no cover - must never be called
        raise AssertionError("no request may be sent")

    with pytest.raises(ModelException) as error:
        build_ocr(resolve_provider("Mistral"), name, KEY, "https://ocr.example.test", llm_settings=_settings(), allow_private=False,
                  transport=httpx.MockTransport(handler), resolve=PUBLIC).parse_pdf(PDF, PAGE_SIZES, {1})
    assert error.value.code == LLMErrorCode.ERROR_INVALID_REQUEST


@pytest.mark.parametrize(("response", "code"), [
    (_json({"error": {"message": f"bad key {KEY}"}}, 401), LLMErrorCode.ERROR_AUTHENTICATION),
    (_json({"message": "slow down"}, 429, {"retry-after": "3"}), LLMErrorCode.ERROR_RATE_LIMIT),
    (_json({"x": 1}, 500), LLMErrorCode.ERROR_SERVER),
    (httpx.Response(302, headers={"location": "http://127.0.0.1/steal"}), LLMErrorCode.ERROR_GENERIC),
    (httpx.Response(200, content=b"not json", headers={"content-type": "application/json"}), LLMErrorCode.ERROR_GENERIC),
    (_json({"pages": [{"index": 7, "markdown": "x"}]}), LLMErrorCode.ERROR_GENERIC),  # a page that was not requested
    (_json({"pages": [{"index": 0, "markdown": 5}]}), LLMErrorCode.ERROR_GENERIC),
    (_json({"pages": "nope"}), LLMErrorCode.ERROR_GENERIC),
    (_json({"pages": [_mistral_page(0, "a"), _mistral_page(0, "b")]}), LLMErrorCode.ERROR_GENERIC),  # duplicate page
])
def test_mistral_failures_are_typed_and_never_follow_redirects(response, code):
    driver = _driver("Mistral", "mistral-ocr-2505", httpx.MockTransport(lambda request: response))
    with pytest.raises(ModelException) as error:
        driver.parse_pdf(PDF, PAGE_SIZES, {1})
    assert error.value.code == code
    assert "10.1.2.3" not in str(error.value) and "127.0.0.1" not in error.value.safe_message


def test_mistral_oversized_answer_is_cut_off():
    big = _json({"pages": [{"index": 0, "markdown": "x" * (9 * 1024 * 1024)}]})
    with pytest.raises(ModelException) as error:
        _driver("Mistral", "mistral-ocr-2505", httpx.MockTransport(lambda request: big)).parse_pdf(PDF, PAGE_SIZES, {1})
    assert error.value.code == LLMErrorCode.ERROR_GENERIC


def _paddle_result(width=1200, height=800, blocks=None):
    blocks = blocks if blocks is not None else [
        {"block_label": "doc_title", "block_content": "Lighthouse 52", "block_bbox": [100, 80, 600, 160], "block_order": 1},
        {"block_label": "text", "block_content": "Owner 73 keeps the light.", "block_bbox": [100, 200, 1100, 300], "block_order": 2},
        {"block_label": "table", "block_content": "<table><tr><td>Owner</td><td>73</td></tr></table>", "block_bbox": [100, 400, 700, 560], "block_order": 3},
        {"block_label": "image", "block_content": "", "block_bbox": [800, 400, 1100, 700], "block_order": None},
    ]
    return {"result": {"layoutParsingResults": [{"prunedResult": {"width": width, "height": height, "parsing_res_list": blocks}, "markdown": {"text": "x"}}]}}


class PaddleProvider:
    def __init__(self, states=("pending", "running", "done"), lines=None, result_host="results.example.test", error="", job_status=200):
        self.states, self.lines, self.result_host, self.error, self.job_status = list(states), lines, result_host, error, job_status
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        path = request.url.path
        if request.method == "POST" and path == "/api/v2/ocr/jobs":
            return _json({"data": {"jobId": "job-1"}}, self.job_status)
        if path == "/api/v2/ocr/jobs/job-1":
            state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
            data = {"jobId": "job-1", "state": state, "errorMsg": self.error}
            if state == "done":
                data["resultUrl"] = {"jsonUrl": f"https://{self.result_host}/result/job-1.jsonl"}
            return _json({"data": data})
        if request.url.host == self.result_host:
            lines = self.lines if self.lines is not None else [_paddle_result(), _paddle_result(blocks=[])]
            return httpx.Response(200, content="\n".join(json.dumps(line) for line in lines).encode(), headers={"content-type": "application/jsonl"})
        return httpx.Response(404)


def test_paddleocr_submits_one_job_polls_status_and_scales_boxes_to_pdf_points():
    provider, clock = PaddleProvider(), Clock()
    driver = _driver("PaddleOCR", "PP-StructureV3", httpx.MockTransport(provider), clock=clock, sleep=clock.advance)
    result = driver.parse_pdf(PDF, PAGE_SIZES, {1, 2})
    posts = [r for r in provider.requests if r.method == "POST"]
    assert len(posts) == 1 and posts[0].headers["authorization"] == f"bearer {KEY}"
    assert b"PP-StructureV3" in posts[0].content and b"%PDF-" in posts[0].content
    statuses = [r for r in provider.requests if r.url.path == "/api/v2/ocr/jobs/job-1"]
    assert len(statuses) == 3 and clock.now > 0
    fetched = [r for r in provider.requests if r.url.host == "results.example.test"]
    assert len(fetched) == 1 and "authorization" not in fetched[0].headers  # the key never goes to a provider-chosen address
    title, text, table = result.blocks
    assert (title.kind, title.text, title.heading_level, title.layout_label) == ("heading", "Lighthouse 52", 1, "Title")
    assert title.boxes[0].page == 1
    assert (title.boxes[0].x0, title.boxes[0].top, title.boxes[0].x1, title.boxes[0].bottom) == (50.0, 40.0, 300.0, 80.0)  # 1200x800 px -> 600x400 pt
    assert text.text == "Owner 73 keeps the light." and text.layout_label == "Text"
    assert table.kind == "table" and "Owner" in table.text and "73" in table.text and table.layout_label == "Table"
    assert result.pages == 2


def test_paddleocr_a_result_that_does_not_cover_every_page_is_refused():
    provider = PaddleProvider(lines=[_paddle_result()])
    driver = _driver("PaddleOCR", "PP-StructureV3", httpx.MockTransport(provider), clock=(c := Clock()), sleep=c.advance)
    with pytest.raises(ModelException) as error:
        driver.parse_pdf(PDF, PAGE_SIZES, {1, 2})
    assert error.value.code == LLMErrorCode.ERROR_GENERIC


def test_paddleocr_pages_outside_the_selection_are_dropped():
    lines = [_paddle_result(), _paddle_result(blocks=[{"block_label": "text", "block_content": "Second page", "block_bbox": [0, 0, 100, 40]}])]
    provider = PaddleProvider(lines=lines)
    result = _driver("PaddleOCR", "PP-StructureV3", httpx.MockTransport(provider), clock=(c := Clock()), sleep=c.advance).parse_pdf(PDF, PAGE_SIZES, {2})
    assert [b.text for b in result.blocks] == ["Second page"] and result.blocks[0].boxes[0].page == 2


@pytest.mark.parametrize("blocks", [
    [{"block_label": "mystery_region", "block_content": "x", "block_bbox": [0, 0, 10, 10]}],  # unknown label
    [{"block_label": "text", "block_content": "x", "block_bbox": [50, 50, 10, 10]}],  # inverted box
    [{"block_label": "text", "block_content": "x", "block_bbox": [0, 0, 5000, 10]}],  # far outside the page
    [{"block_label": "text", "block_content": "x", "block_bbox": [0, 0, float("nan"), 10]}],
    [{"block_label": "text", "block_content": 7, "block_bbox": [0, 0, 10, 10]}],
    [{"block_label": "text", "block_content": "x"}],
])
def test_paddleocr_malformed_output_is_refused_not_repaired(blocks):
    provider = PaddleProvider(lines=[_paddle_result(blocks=blocks), _paddle_result(blocks=[])])
    driver = _driver("PaddleOCR", "PP-StructureV3", httpx.MockTransport(provider), clock=(c := Clock()), sleep=c.advance)
    with pytest.raises(ModelException) as error:
        driver.parse_pdf(PDF, PAGE_SIZES, {1})
    assert error.value.code == LLMErrorCode.ERROR_GENERIC


def test_paddleocr_polling_is_bounded_by_a_deadline_and_checks_cancel():
    clock = Clock()
    provider = PaddleProvider(states=("running",))
    driver = _driver("PaddleOCR", "PP-StructureV3", httpx.MockTransport(provider), clock=clock, sleep=clock.advance)
    with pytest.raises(ModelException) as error:
        driver.parse_pdf(PDF, PAGE_SIZES, {1})
    assert error.value.code == LLMErrorCode.ERROR_TIMEOUT
    assert 100 <= clock.now <= 200 and len([r for r in provider.requests if r.method == "POST"]) == 1

    class Stop(Exception):
        pass

    def check():
        raise Stop

    cancelled = PaddleProvider(states=("running",))
    with pytest.raises(Stop):
        _driver("PaddleOCR", "PP-StructureV3", httpx.MockTransport(cancelled), clock=Clock(), sleep=lambda s: None).parse_pdf(PDF, PAGE_SIZES, {1}, check=check)
    assert [r.method for r in cancelled.requests].count("GET") <= 1


def test_paddleocr_failed_job_is_a_typed_refusal_that_hides_the_key():
    provider = PaddleProvider(states=("failed",), error=f"cannot read file with {KEY}")
    driver = _driver("PaddleOCR", "PP-StructureV3", httpx.MockTransport(provider), clock=(c := Clock()), sleep=c.advance)
    with pytest.raises(ModelException) as error:
        driver.parse_pdf(PDF, PAGE_SIZES, {1})
    assert error.value.code == LLMErrorCode.ERROR_INVALID_REQUEST
    assert KEY not in error.value.safe_message


@pytest.mark.parametrize("result_host", ["127.0.0.1", "localhost", "10.1.2.3", "devrag-mysql"])
@pytest.mark.parametrize("allow_private", [False, True])
def test_paddleocr_result_address_chosen_by_the_provider_gets_no_internal_exception(result_host, allow_private):
    provider = PaddleProvider(result_host=result_host)
    resolver = lambda host, port: ["127.0.0.1"] if host in {"127.0.0.1", "localhost"} else (["10.1.2.3"] if host == "10.1.2.3" else (["172.18.0.5"] if host == "devrag-mysql" else ["93.184.216.34"]))  # noqa: E731
    driver = _driver("PaddleOCR", "PP-StructureV3", httpx.MockTransport(provider), resolve=resolver, clock=(c := Clock()), sleep=c.advance,
                     deny=("devrag-mysql",), allow_private=allow_private)
    with pytest.raises(ModelException) as error:
        driver.parse_pdf(PDF, PAGE_SIZES, {1})
    assert error.value.code == LLMErrorCode.ERROR_INVALID_REQUEST
    assert not [r for r in provider.requests if r.url.host == result_host]


def test_paddleocr_custom_private_origin_can_serve_its_own_result_without_credentials():
    provider = PaddleProvider(states=("done",), result_host="ocr.example.test")
    driver = _driver("PaddleOCR", "PP-StructureV3", httpx.MockTransport(provider), allow_private=True, resolve=PRIVATE)
    assert driver.parse_pdf(PDF, PAGE_SIZES, {1}).blocks
    assert "authorization" not in provider.requests[-1].headers


def test_a_private_configured_base_url_is_refused_unless_the_existing_workspace_setting_allows_it():
    provider = PaddleProvider()
    with pytest.raises(ModelException) as error:
        _driver("PaddleOCR", "PP-StructureV3", httpx.MockTransport(provider), base="http://10.1.2.3:8080", resolve=PRIVATE).parse_pdf(PDF, PAGE_SIZES, {1})
    assert error.value.code == LLMErrorCode.ERROR_INVALID_REQUEST and provider.requests == []
    with pytest.raises(ModelException) as error:
        _driver("Mistral", "mistral-ocr-2505", httpx.MockTransport(provider), base="http://devrag-mysql", resolve=PRIVATE, deny=("devrag-mysql",), allow_private=True).parse_pdf(PDF, PAGE_SIZES, {1})
    assert provider.requests == []  # the project's own hosts stay denied even when private ranges are allowed


def test_documented_default_provider_address_skips_only_the_dns_check_not_the_shape_check():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return _json({"pages": [_mistral_page(0, "ok text")]})

    from rag.llm.ocr_model import build_ocr

    driver = build_ocr(resolve_provider("Mistral"), "mistral-ocr-2505", KEY, None, llm_settings=_settings(), allow_private=False,
                       transport=httpx.MockTransport(handler), resolve=lambda h, p: (_ for _ in ()).throw(AssertionError("no DNS for the default host")))
    assert driver.parse_pdf(PDF, PAGE_SIZES, {1}).blocks[0].text == "ok text"
    assert calls == ["https://api.mistral.ai/v1/ocr"]


# ----------------------------------------------------------------------------- bundle, probes, selection and routing


class _Credential(SimpleNamespace):
    pass


def _bundle(monkeypatch, provider="Mistral", model="mistral-ocr-2505", transport=None):
    credential = _Credential(provider=provider, model=model, instance="default", api_key=KEY, api_base="https://ocr.example.test", api_version=None, max_tokens=8192)
    monkeypatch.setattr(llm_service.tenant_llm_service, "get_credential", lambda llm, tenant, ref, model_type=None: credential if model_type == "ocr" else None)
    monkeypatch.setattr(llm_service.tenant_llm_service, "internal_hosts", lambda settings: ())
    used = []
    monkeypatch.setattr(llm_service.tenant_llm_service, "add_used_tokens", lambda *args: used.append(args))
    settings = get_settings()
    settings = dataclasses.replace(settings, llm=dataclasses.replace(settings.llm, allow_private_base_urls=False))
    bundle = llm_service.LLMBundle("a" * 32, f"{model}@{provider}", "ocr", settings=settings)
    if transport is not None:
        bundle._driver._transport, bundle._driver._resolve = transport, PUBLIC
    return bundle, used


def test_llm_bundle_exposes_a_typed_ocr_operation_and_counts_usage(monkeypatch):
    transport = httpx.MockTransport(lambda request: _json({"pages": [_mistral_page(0, "Lighthouse 52")], "usage_info": {"pages_processed": 1}}))
    bundle, used = _bundle(monkeypatch, transport=transport)
    assert "ocr" in llm_service.MODEL_TYPES and repr(bundle).endswith("type='ocr')")
    blocks = bundle.ocr_pdf(PDF, PAGE_SIZES, {1})
    assert [b.text for b in blocks] == ["Lighthouse 52"]
    assert used and used[0][1:3] == ("Mistral", "mistral-ocr-2505") and used[0][3] == 1  # one processed page


def test_llm_bundle_maps_provider_failures_to_service_errors_without_the_key(monkeypatch, caplog):
    transport = httpx.MockTransport(lambda request: _json({"error": {"message": f"rejected {KEY}"}}, 401))
    bundle, used = _bundle(monkeypatch, transport=transport)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ServiceError) as error:
        bundle.ocr_pdf(PDF, PAGE_SIZES, {1})
    assert error.value.reason == "provider_refused" and KEY not in error.value.message and KEY not in caplog.text and used == []


def test_a_vision_model_is_not_an_ocr_model(monkeypatch):
    monkeypatch.setattr(llm_service.tenant_llm_service, "get_credential", lambda llm, tenant, ref, model_type=None: None)
    with pytest.raises(ServiceError) as error:
        llm_service.LLMBundle("a" * 32, "gpt-4o@OpenAI", "ocr")
    assert error.value.reason == "model_unavailable"


def test_provider_save_probe_sends_one_tiny_document_for_an_ocr_model(monkeypatch):
    from rag.llm import ocr_model

    seen = []
    monkeypatch.setattr(ocr_model.OcrBase, "probe", lambda self: seen.append((self.spec.name, self.model_name)))
    settings = SimpleNamespace(llm=_settings(), deepdoc=SimpleNamespace())
    monkeypatch.setattr(provider_service.tenant_llm_service, "internal_hosts", lambda s: ())
    spec = resolve_provider("Mistral")
    got = provider_service._test_model(settings, spec, provider_service.ModelRequest("mistral-ocr-2505", "ocr"), KEY, None, None)
    assert got is None and seen == [("Mistral", "mistral-ocr-2505")]
    provider_service.check_model_names(spec, "default", [provider_service.ModelRequest("mistral-ocr-2505", "ocr")])
    provider_service._check_model_list(spec, "default", [provider_service.ModelRequest("mistral-ocr-2505", "ocr")])
    with pytest.raises(ServiceError):  # OpenAI offers no OCR type
        provider_service._check_model_list(resolve_provider("OpenAI"), "default", [provider_service.ModelRequest("gpt-4o", "ocr")])
    with pytest.raises(ServiceError):  # Mistral OCR models are not chat models
        provider_service._check_model_list(spec, "default", [provider_service.ModelRequest("mistral-ocr-2505", "chat")])


def test_parser_config_carries_a_bounded_ocr_model_choice():
    assert validate_parser_config({"layout_recognize": "mistral", "ocr_model": "mistral-ocr-2505@Mistral"})["ocr_model"] == "mistral-ocr-2505@Mistral"
    with pytest.raises(ServiceError) as error:
        validate_parser_config({"layout_recognize": "mistral", "ocr_model": "x" * 129})
    assert error.value.data == {"field": "ocr_model"}


def test_pipeline_selects_the_default_or_explicit_ocr_model_and_refuses_a_mismatch(monkeypatch):
    from rag.svr import pipeline
    from rag.svr.failure import TaskFailure

    monkeypatch.setattr("api.db.services.tenant_model_service.get_defaults", lambda tenant: SimpleNamespace(ocr="mistral-ocr-2505@Mistral"))
    ctx = lambda config: SimpleNamespace(tenant_id="a" * 32, parser_config=config)  # noqa: E731
    assert pipeline._ocr_model_id(ctx({"layout_recognize": "mistral"})) == "mistral-ocr-2505@Mistral"
    assert pipeline._ocr_model_id(ctx({"layout_recognize": "paddleocr", "ocr_model": "PP-StructureV3@PaddleOCR"})) == "PP-StructureV3@PaddleOCR"
    for config in ({"layout_recognize": "paddleocr"}, {"layout_recognize": "mistral", "ocr_model": "PP-StructureV3@PaddleOCR"}, {"layout_recognize": "mistral", "ocr_model": "x@y@Bad"}):
        with pytest.raises(TaskFailure) as failure:
            pipeline._ocr_model_id(ctx(config))
        assert failure.value.code == "model_unavailable"
    monkeypatch.setattr("api.db.services.tenant_model_service.get_defaults", lambda tenant: SimpleNamespace(ocr=""))
    with pytest.raises(TaskFailure):
        pipeline._ocr_model_id(ctx({"layout_recognize": "mistral"}))


def test_pdf_parse_routes_selected_ocr_backend_without_silent_fallback(monkeypatch, tmp_path):
    from rag.parsers import deepdoc_client, pdf
    from rag.parsers.types import ParsedBlock, ParseReport, SourceFile

    path = tmp_path / "source.pdf"
    path.write_bytes(PDF)
    source = SourceFile(path, "pdf", len(PDF))
    settings = SimpleNamespace(deepdoc=SimpleNamespace(url="http://deepdoc:9390", api_token="t" * 32, timeout_seconds=5))
    monkeypatch.setattr(deepdoc_client.DeepDocClient, "document_info", lambda self, p, **kw: {"schema_version": 1, "pages_total": 2, "page_sizes": {"1": [600, 400], "2": [600, 400]}})
    calls = []

    def ocr(content, page_sizes, selected):
        calls.append((content, page_sizes, selected))
        return [ParsedBlock("from ocr", page_sizes={1: (600.0, 400.0)})]

    report = ParseReport()
    blocks = list(pdf.parse(source, report, page_range=(0, 1), settings=settings, parser_config={"layout_recognize": "mistral"}, ocr=ocr))
    assert [b.text for b in blocks] == ["from ocr"] and calls == [(PDF, {1: (600.0, 400.0), 2: (600.0, 400.0)}, {1})]
    assert report.layout_backend == "mistral" and report.pages_total == 1 and report.pages_without_text == 0
    with pytest.raises(deepdoc_client.NativeUnavailable):  # no OCR operation supplied: refuse, never fall back to DeepDoc
        list(pdf.parse(source, ParseReport(), settings=settings, parser_config={"layout_recognize": "paddleocr"}))


def test_deepdoc_info_reports_exact_page_sizes_only_when_asked(repo_root):
    from deepdoc import pdf_service
    from test.helpers.planted import planted_pdf

    plain = pdf_service.process("info", planted_pdf(), {}, None)
    assert "page_sizes" not in plain
    sized = pdf_service.process("info", planted_pdf(), {"page_sizes": True}, None)
    assert sorted(sized["page_sizes"]) == ["1", "2", "3"] and all(len(v) == 2 and all(x > 0 for x in v) for v in sized["page_sizes"].values())


def test_worker_parse_and_chunk_turns_selected_ocr_blocks_into_chunks_through_the_real_chunker(monkeypatch, tmp_path):
    """The worker's own parse step: DeepDoc supplies page sizes, the tenant OCR driver supplies blocks, the real naive chunker makes chunks."""
    from contextlib import nullcontext

    from rag.parsers import deepdoc_client
    from rag.parsers.types import ParseReport
    from rag.svr import pipeline
    from rag.svr.control import TaskControl

    path = tmp_path / "source.pdf"
    path.write_bytes(PDF)
    monkeypatch.setattr(deepdoc_client.DeepDocClient, "document_info", lambda self, p, **kw: {"schema_version": 1, "pages_total": 2, "page_sizes": {"1": [600, 400], "2": [600, 400]}})
    monkeypatch.setattr(pipeline.document_asset_service, "current_generation", lambda ctx: None)
    monkeypatch.setattr(pipeline.document_asset_service, "persist_assets", lambda *args, **kwargs: [])
    transport = httpx.MockTransport(lambda request: _json({"pages": [_mistral_page(0, "# Lighthouse 52\n\nOwner 73 keeps the light."), _mistral_page(1, "Second page text")]}))
    driver = _driver("Mistral", "mistral-ocr-2505", transport)
    sent = []

    def ocr_pdf(content, sizes, selected, model_id, ctx, control):
        sent.append(model_id)
        return driver.parse_pdf(content, sizes, selected).blocks

    monkeypatch.setattr("api.db.services.tenant_model_service.get_defaults", lambda tenant: SimpleNamespace(ocr="mistral-ocr-2505@Mistral"))
    settings = SimpleNamespace(deepdoc=SimpleNamespace(url="http://deepdoc:9390", api_token="t" * 32, timeout_seconds=5), ingest=SimpleNamespace(xlsx_max_cells=1000))
    deps = SimpleNamespace(settings=settings, embedder=SimpleNamespace(ocr_pdf=ocr_pdf), storage=None,
                           limiters=SimpleNamespace(chunk_limiter=nullcontext(), minio_limiter=nullcontext()))
    ctx = SimpleNamespace(parser_id="naive", doc_suffix=".pdf", tenant_id="a" * 32, task_id="t" * 32, from_page=0, to_page=1000000,
                          parser_config={"layout_recognize": "mistral", "chunk_token_num": 128, "delimiter": "\n", "overlapped_percent": 0})
    report = ParseReport()
    chunks = pipeline._parse_and_chunk(ctx, deps, TaskControl(), path, report)
    text = "\n".join(chunk.text for chunk in chunks)
    assert "Lighthouse 52" in text and "Owner 73 keeps the light." in text and "Second page text" in text
    assert sent == ["mistral-ocr-2505@Mistral"] and report.layout_backend == "mistral" and report.pages_total == 2


@pytest.mark.parametrize("backend", ["mistral", "paddleocr"])
def test_selected_ocr_backend_is_preserved_in_finished_document_ledger(backend: str) -> None:
    # Found by the real-stack e2e run: the ledger pattern only knew deepdoc-onnx, docling and mineru, so an OCR parse lost its backend.
    from rag.svr.progress import _counts_dsl, _summarise

    task = SimpleNamespace(progress=1, retry_count=1,
                           progress_msg=f"[pages] total=3 without_text=0\n[layout] backend={backend} regions=4")
    ledger = _counts_dsl(_summarise([task]), 2)
    assert ledger["layout_backend"] == backend and ledger["layout_regions"] == 4
