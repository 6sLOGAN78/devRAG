# ruff: noqa: F401, F811  (pytest fixtures are imported by name from the neighbouring integration modules)
"""PaddleOCR and Mistral OCR models against the real database, sealed keys, worker pipeline and DeepDoc (plan 06-27).

The providers are the loopback fake from ``test.helpers.fake_provider``: the other end of the wire, never a stub of devRag code.
No external provider is called and no real credential is used; keys are made-up and built from parts.
"""

from dataclasses import replace

import pytest

from api.db.services import tenant_llm_service as credentials
from api.db.services import tenant_model_service as models
from api.db.services.llm_service import LLMBundle
from api.db.services.provider_service import ModelRequest, SaveRequest, save_provider
from api.db.services.service_errors import ServiceError
from common.model_ref import ModelRef
from common.settings import DeepDocSettings
from test.helpers.ingest import add_document, add_task, begin_run, indexed, run_task
from test.helpers.planted import planted_pdf
from test.integration import test_pipeline_failures as pipeline_base
from test.integration import test_tenant_model_service as base
from test.integration.test_provider_service import limiter as provider_limiter
from test.integration.test_provider_service import make_settings

pytestmark = pytest.mark.integration

_bound_database = base._bound_database
llm = base.llm
account = base.account
registry = pipeline_base.registry
fake = pipeline_base.fake
world = pipeline_base.world

PDF = planted_pdf()  # three pages, 595 x 842 points
PAGE_SIZES = {1: (595.0, 842.0), 2: (595.0, 842.0), 3: (595.0, 842.0)}


def _save(account, fake, provider, model, limiter, settings=None, **extra):
    # make_settings() draws a fresh random key store each call, so a test that reads the sealed key back must pass the same settings.
    return save_provider(settings or make_settings(), SaveRequest(tenant_id=account.tenant_id, provider=provider, api_key=base.fake_key(), base_url=fake.root,
                                                       models=(ModelRequest(model, "ocr"),), **extra), limiter=limiter)


@pytest.mark.parametrize(("provider", "model", "probe_path"), [("Mistral", "mistral-ocr-2505", "/v1/ocr"), ("PaddleOCR", "PP-StructureV3", "/api/v2/ocr/jobs")])
def test_provider_probe_seals_key_and_only_the_owning_workspace_can_run_it(account, fake, provider_limiter, provider, model, probe_path):
    settings = make_settings()
    saved = _save(account, fake, provider, model, provider_limiter, settings=settings)
    assert [(m.model, m.model_type) for m in saved.models] == [(model, "ocr")]
    probes = [r for r in fake.requests if r.method == "POST" and r.path == probe_path]
    assert len(probes) == 1  # one tiny submit, no retry
    assert models.list_models(account.tenant_id, "ocr")[0].composite == f"{model}@{provider}"
    assert models.list_models(account.tenant_id, "vision") == [] and models.list_models(account.tenant_id, "asr") == []
    ref = ModelRef(model, "default", provider)
    assert credentials.get_credential(settings.llm, account.tenant_id, ref, "ocr") is not None
    assert credentials.get_credential(settings.llm, account.tenant_id, ref, "vision") is None  # an OCR model is not a vision model
    assert credentials.get_credential(settings.llm, "0" * 32, ref, "ocr") is None  # another workspace sees nothing
    with pytest.raises(ServiceError) as other:
        LLMBundle("0" * 32, ref.composite, "ocr", settings=settings)
    assert other.value.reason == "model_unavailable"
    bundle = LLMBundle(account.tenant_id, ref.composite, "ocr", settings=settings)
    blocks = bundle.ocr_pdf(PDF, PAGE_SIZES, {1})
    assert any("Lighthouse 52" in b.text for b in blocks) and any("Owner 73" in b.text for b in blocks)
    assert bundle.last_usage is not None and bundle.last_usage.total_tokens >= 1  # processed pages are counted
    assert base.fake_key() not in repr(bundle)


@pytest.mark.parametrize(("provider", "model"), [("Mistral", "fake-401"), ("PaddleOCR", "fake-401")])
def test_a_refused_probe_stores_nothing_and_never_echoes_the_key(account, fake, provider_limiter, provider, model):
    with pytest.raises(ServiceError) as refused:
        _save(account, fake, provider, model, provider_limiter)
    assert refused.value.reason == "provider_refused"
    assert models.list_models(account.tenant_id, "ocr") == []
    assert base.fake_key() not in refused.value.message


@pytest.mark.parametrize("provider", ["Mistral", "PaddleOCR"])
def test_a_latest_alias_is_refused_before_any_provider_call(account, fake, provider_limiter, provider):
    with pytest.raises(ServiceError):
        _save(account, fake, provider, "model-latest", provider_limiter)
    assert not [r for r in fake.requests if r.method == "POST"] and models.list_models(account.tenant_id, "ocr") == []


@pytest.mark.parametrize(("backend", "provider", "model"), [("mistral", "Mistral", "mistral-ocr-2505"), ("paddleocr", "PaddleOCR", "PP-StructureV3")])
def test_worker_indexes_ocr_text_from_the_selected_model_type(world, fake, backend, provider, model):
    from test.conftest import stack_env

    models.save_instance(world.settings.llm, world.owner.tenant_id, provider, "default", api_key=world.api_key, api_base=fake.root, api_version=None,
                         models=[models.NewModel(model, "ocr", None, 8192)], replace_key=True)
    token = stack_env().get("DEEPDOC_API_TOKEN")
    assert token
    settings = replace(world.settings, deepdoc=DeepDocSettings(url="http://127.0.0.1:9390", api_token=token))
    doc = add_document(world, "scan.pdf", PDF, parser_config={"layout_recognize": backend, "ocr_model": f"{model}@{provider}"})
    task = add_task(doc)
    begin_run(doc)
    result = run_task(world, task, deps=world.deps(settings=settings))
    rows = indexed(world, doc_id=[doc])
    text = "\n".join(row["content_with_weight"] for row in rows)
    assert result.chunk_count == len(rows) >= 1
    assert "Lighthouse 52" in text and "Owner 73 keeps the light." in text and "Page 3 text" in text
    ocr_calls = [r for r in fake.requests if r.method == "POST" and r.path in {"/v1/ocr", "/api/v2/ocr/jobs"}]
    assert len(ocr_calls) == 1  # the whole PDF goes out once
    assert world.api_key in ocr_calls[0].headers["authorization"]
    if backend == "paddleocr":  # boxes are scaled from the 1190 x 1684 pixel canvas to 595 x 842 points
        positions = [row["position_int"] for row in rows if "Lighthouse 52" in row["content_with_weight"]]
        assert positions and positions[0][0][0] == 1
    else:
        assert all(row["position_int"] == [] for row in rows)  # Mistral supplies no geometry; none is invented


@pytest.mark.parametrize(("backend", "ref"), [("mistral", "PP-StructureV3@PaddleOCR"), ("paddleocr", "mistral-ocr-2505@Mistral"), ("mistral", "")])
def test_selection_without_a_matching_model_fails_typed_without_any_provider_call_or_fallback(world, fake, caplog, backend, ref):
    from test.conftest import stack_env

    token = stack_env().get("DEEPDOC_API_TOKEN")
    settings = replace(world.settings, deepdoc=DeepDocSettings(url="http://127.0.0.1:9390", api_token=token))
    config = {"layout_recognize": backend, **({"ocr_model": ref} if ref else {})}
    doc = add_document(world, "scan.pdf", PDF, parser_config=config)
    task = add_task(doc)
    begin_run(doc)
    failure = pipeline_base.fails(world, task, caplog, deps=world.deps(settings=settings))
    assert failure.code == "model_unavailable"
    assert not [r for r in fake.requests if r.path in {"/v1/ocr", "/api/v2/ocr/jobs"}]
    assert indexed(world, doc_id=[doc]) == []


def test_a_failed_provider_job_is_typed_and_replays_nothing(world, fake):
    from test.conftest import stack_env

    models.save_instance(world.settings.llm, world.owner.tenant_id, "PaddleOCR", "default", api_key=world.api_key, api_base=fake.root, api_version=None,
                         models=[models.NewModel("fake-ocr-failed", "ocr", None, 8192)], replace_key=True)
    token = stack_env().get("DEEPDOC_API_TOKEN")
    settings = replace(world.settings, deepdoc=DeepDocSettings(url="http://127.0.0.1:9390", api_token=token))
    doc = add_document(world, "scan.pdf", PDF, parser_config={"layout_recognize": "paddleocr", "ocr_model": "fake-ocr-failed@PaddleOCR"})
    task = add_task(doc)
    begin_run(doc)
    with pytest.raises(Exception) as failure:
        run_task(world, task, deps=world.deps(settings=settings))
    assert getattr(failure.value, "code", "") == "provider_refused"
    assert indexed(world, doc_id=[doc]) == [] and len([r for r in fake.requests if r.path == "/api/v2/ocr/jobs"]) == 1
