"""OCR model capability, the Mistral driver, selection and routing (Plan 06-27). Providers here exist only inside this file."""

import base64
import json
import logging
from types import SimpleNamespace

import httpx
import pytest

from api.db.services import llm_service, model_defaults_service, provider_service, tenant_model_service
from api.db.services.parser_config import validate_parser_config
from api.db.services.service_errors import ServiceError
from common.model_capabilities import TYPE_BITS, legacy_types, legacy_union, types_for_bits
from common.settings import DeepDocSettings, LlmSettings
from rag.llm import PROVIDER_SPECS, UnknownProvider, resolve_provider
from rag.llm.errors import LLMErrorCode, ModelException
from test.helpers.app import memory_settings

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


# ----------------------------------------------------------------------------- Mistral (deterministic, in-process provider)


PUBLIC = lambda host, port: ["93.184.216.34"]  # noqa: E731 - a public address, so no DNS is needed
PRIVATE = lambda host, port: ["10.1.2.3"]  # noqa: E731
KEY = "-".join(("ocr", "test", "key", "9f3a1c77"))
PAGE_SIZES = {1: (600.0, 400.0), 2: (600.0, 400.0)}
PDF = b"%PDF-1.4\n%test-only\n"


def _settings(**changes):
    return LlmSettings(max_retries=0, **changes)


def _driver(provider, model, transport, *, base="https://ocr.example.test", allow_private=False, resolve=PUBLIC, deny=()):
    from rag.llm.ocr_model import build_ocr

    return build_ocr(resolve_provider(provider), model, KEY, base, llm_settings=_settings(), allow_private=allow_private, deny_hosts=deny,
                     transport=transport, resolve=resolve)


def _json(body, status=200, headers=None):
    return httpx.Response(status, json=body, headers=headers)


def test_registry_offers_mistral_as_an_ocr_only_provider():
    names = {spec.name: spec for spec in PROVIDER_SPECS}
    assert names["Mistral"].model_types == ("ocr",) and names["Mistral"].key == "required"
    assert resolve_provider("mistral").name == "Mistral"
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


@pytest.mark.parametrize(("base", "options"), [("http://10.1.2.3:8080", {}), ("http://devrag-mysql", {"deny": ("devrag-mysql",), "allow_private": True})])
def test_a_private_or_internal_base_url_is_refused_before_any_request(base, options):
    """A private address needs the workspace setting; the project's own hosts stay denied even with it."""
    sent = []

    def handler(request):
        sent.append(request)
        return _json({"pages": [_mistral_page(0, "ok text")]})

    with pytest.raises(ModelException) as error:
        _driver("Mistral", "mistral-ocr-2505", httpx.MockTransport(handler), base=base, resolve=PRIVATE, **options).parse_pdf(PDF, PAGE_SIZES, {1})
    assert error.value.code == LLMErrorCode.ERROR_INVALID_REQUEST and sent == []
    assert _driver("Mistral", "mistral-ocr-2505", httpx.MockTransport(handler), base="http://10.1.2.3:8080", resolve=PRIVATE, allow_private=True).parse_pdf(PDF, PAGE_SIZES, {1}).blocks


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
    bundle = llm_service.LLMBundle("a" * 32, f"{model}@{provider}", "ocr", settings=memory_settings())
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
        llm_service.LLMBundle("a" * 32, "gpt-4o@OpenAI", "ocr", settings=memory_settings())
    assert error.value.reason == "model_unavailable"


def test_provider_save_probe_sends_one_tiny_document_for_an_ocr_model(monkeypatch):
    from rag.llm import ocr_model

    seen = []
    monkeypatch.setattr(ocr_model.OcrBase, "probe", lambda self: seen.append((self.spec.name, self.model_name)))
    settings = SimpleNamespace(llm=_settings(), deepdoc=SimpleNamespace())
    monkeypatch.setattr(provider_service.tenant_llm_service, "internal_hosts", lambda s: ())
    spec = resolve_provider("Mistral")
    got = provider_service._test_model(settings, "t", spec, provider_service.ModelRequest("mistral-ocr-2505", "ocr"), KEY, None, None)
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
    assert pipeline._ocr_model_id(ctx({"layout_recognize": "mistral", "ocr_model": "mistral-ocr-2512@Mistral"})) == "mistral-ocr-2512@Mistral"
    for config in ({"layout_recognize": "other"}, {"layout_recognize": "mistral", "ocr_model": "gpt-4o@OpenAI"}, {"layout_recognize": "mistral", "ocr_model": "x@y@Bad"}):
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
        list(pdf.parse(source, ParseReport(), settings=settings, parser_config={"layout_recognize": "mistral"}))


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
    settings = SimpleNamespace(deepdoc=DeepDocSettings(url="http://deepdoc:9390", api_token="t" * 32, timeout_seconds=5), ingest=SimpleNamespace(xlsx_max_cells=1000))
    deps = SimpleNamespace(settings=settings, embedder=SimpleNamespace(ocr_pdf=ocr_pdf), storage=None,
                           limiters=SimpleNamespace(chunk_limiter=nullcontext(), minio_limiter=nullcontext()))
    ctx = SimpleNamespace(parser_id="naive", doc_suffix=".pdf", tenant_id="a" * 32, task_id="t" * 32, from_page=0, to_page=1000000,
                          parser_config={"layout_recognize": "mistral", "chunk_token_num": 128, "delimiter": "\n", "overlapped_percent": 0})
    report = ParseReport()
    chunks = pipeline._parse_and_chunk(ctx, deps, TaskControl(), path, report)
    text = "\n".join(chunk.text for chunk in chunks)
    assert "Lighthouse 52" in text and "Owner 73 keeps the light." in text and "Second page text" in text
    assert sent == ["mistral-ocr-2505@Mistral"] and report.layout_backend == "mistral" and report.pages_total == 2


def test_selected_ocr_backend_is_preserved_in_finished_document_ledger() -> None:
    # Found by the real-stack e2e run: the ledger pattern only knew deepdoc-onnx, docling and mineru, so an OCR parse lost its backend.
    from rag.svr.progress import _counts_dsl, _summarise

    task = SimpleNamespace(progress=1, retry_count=1,
                           progress_msg="[pages] total=3 without_text=0\n[layout] backend=mistral regions=4")
    ledger = _counts_dsl(_summarise([task]), 2)
    assert ledger["layout_backend"] == "mistral" and ledger["layout_regions"] == 4
