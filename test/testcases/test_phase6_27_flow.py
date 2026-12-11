"""A member selects a configured PaddleOCR or Mistral OCR model in Chrome and the worker indexes OCR-derived chunks (plan 06-27).

The providers are the loopback fake from ``test.helpers.fake_provider`` (served to the dockerised app over the dev host alias): the other end
of the wire, never a stub of devRag code. No real provider is called and no real credential exists. Cases that would need a real provider
belong to plan 06-30 and are marked ``live_model``.
"""

import json

import pytest

from test.helpers.accounts import AccountRegistry
from test.helpers.chrome_cdp import ChromeSession
from test.helpers.fake_provider import running_stack_fake_provider
from test.helpers.ingest import chunk_texts, doc_row, start_parse, upload_text, wait_run
from test.helpers.planted import planted_pdf
from test.helpers.uploads import sql
from test.testcases.conftest import BASE_URL
from test.testcases.test_dataset_flow import DEFAULTS, PROVIDERS, create, workspace
from test.testcases.test_provider_flow import api, ok
from test.testcases.test_spa_browser import _set_viewport
from test.testcases.test_spa_ingestion_browser import Scene, _press

pytestmark = pytest.mark.e2e

KEY = "-".join(("ocr", "flow", "key", "0001"))
CASES = [("mistral", "Mistral", "mistral-ocr-2505", "/v1/ocr"), ("paddleocr", "PaddleOCR", "PP-StructureV3", "/api/v2/ocr/jobs")]


def _save_ocr(ingress, owner, fake, provider, model):
    body = {"provider": provider, "api_key": KEY, "base_url": fake.stack_root, "models": [{"name": model, "type": "ocr"}]}
    saved = ok(api(ingress, "PUT", PROVIDERS, owner.token, body=body))
    assert KEY not in json.dumps(saved)
    return f"{model}@{provider}"


def _choose(browser, selector, value):
    browser.evaluate(f"(() => {{ const select = document.querySelector('[data-testid={selector}]');"
                     f"select.value = '{value}'; select.dispatchEvent(new Event('change', {{bubbles:true}})); }})()")
    browser.wait_for(f"document.querySelector('[data-testid={selector}]').value === '{value}'", f"{selector} set to {value}")


@pytest.mark.parametrize(("backend", "provider", "model", "path"), CASES)
def test_member_selects_ocr_model_and_worker_indexes_ocr_chunks(ingress, backend, provider, model, path):
    accounts = AccountRegistry(BASE_URL)
    try:
        with running_stack_fake_provider() as fake:
            owner = workspace(ingress, accounts, fake, f"ocr-{backend}")
            composite = _save_ocr(ingress, owner, fake, provider, model)
            assert [m["id"] for m in ok(api(ingress, "GET", "/api/v1/models", owner.token, params={"type": "ocr"}))] == [composite]
            ok(api(ingress, "PATCH", DEFAULTS, owner.token, body={"ocr": composite}))
            assert ok(api(ingress, "GET", DEFAULTS, owner.token))["ocr"] == composite
            probes = len([r for r in fake.requests if r.method == "POST" and r.path == path])
            assert probes == 1  # the provider-save probe, nothing more
            dataset = ok(create(ingress, owner))["id"]
            doc = upload_text(ingress, owner, dataset, planted_pdf(), "scan.pdf", mime="application/pdf")
            route = f"/api/v1/datasets/{dataset}/documents/{doc['id']}"
            scene = Scene(ingress, owner, fake, dataset)
            with ChromeSession() as browser:
                _set_viewport(browser)
                scene.files(browser)
                _press(browser, "document-more")
                _press(browser, "document-menu-chunking")
                browser.wait_for(f"!!document.querySelector('[data-testid=field-pdf-backend] option[value={backend}]')", f"{backend} offered")
                other = "paddleocr" if backend == "mistral" else "mistral"
                assert not browser.evaluate(f"!!document.querySelector('[data-testid=field-pdf-backend] option[value={other}]')")
                _choose(browser, "field-pdf-backend", backend)
                browser.wait_for("!!document.querySelector('[data-testid=field-ocr-model]')", "OCR model selector")
                assert browser.evaluate("[...document.querySelectorAll('[data-testid=field-ocr-model] option')].map(o=>o.value)") == ["", composite]
                _choose(browser, "field-ocr-model", composite)
                _press(browser, "chunk-method-submit")
                browser.wait_for("!document.querySelector('[data-testid=chunk-method-dialog]')", "OCR choice saved")
            detail = ok(api(ingress, "GET", route, owner.token))
            assert detail["layout_recognize"] == backend and detail["ocr_model"] == composite
            started = start_parse(ingress, owner, dataset, [doc["id"]])
            assert started.status_code == 200, started.text
            row = wait_run(ingress, owner, dataset, doc["id"], "3", timeout=150)
            chunks = chunk_texts(api, ingress, owner.token, dataset, doc["id"])
            assert row["chunk_count"] == len(chunks) and chunks
            text = "\n".join(chunk["text"] for chunk in chunks)
            assert "Lighthouse 52" in text and "Owner 73 keeps the light." in text and "Page 3 text" in text
            sent = [r for r in fake.requests if r.method == "POST" and r.path == path]
            assert len(sent) == probes + 1  # the whole document goes out exactly once
            assert sent[-1].headers["authorization"].lower() == f"{'bearer'} {KEY}".lower()
            records = sql("SELECT `dsl` FROM `pipeline_operation_log` WHERE `document_id`=%s", (doc["id"],))
            ledgers = [json.loads(raw) if isinstance(raw, str) else raw for (raw,) in records]
            assert any(entry.get("layout_backend") == backend for entry in ledgers), ledgers
            boxes = [box for chunk in chunks for box in chunk["positions"]]
            if backend == "paddleocr":  # scaled from the fake's 1190 x 1684 pixel canvas into 595 x 842 points
                assert boxes and all(0 <= b["x0"] < b["x1"] <= 595 and 0 <= b["top"] < b["bottom"] <= 842 for b in boxes)
            else:
                assert boxes == []  # Mistral returns no text geometry and none is invented
    finally:
        accounts.cleanup()


def test_without_a_configured_ocr_model_the_choice_is_not_offered_and_the_refusal_is_typed(ingress):
    accounts = AccountRegistry(BASE_URL)
    try:
        with running_stack_fake_provider() as fake:
            owner = workspace(ingress, accounts, fake, "ocr-none")
            dataset = ok(create(ingress, owner))["id"]
            doc = upload_text(ingress, owner, dataset, planted_pdf(), "scan.pdf", mime="application/pdf")
            route = f"/api/v1/datasets/{dataset}/documents/{doc['id']}"
            scene = Scene(ingress, owner, fake, dataset)
            with ChromeSession() as browser:
                _set_viewport(browser)
                scene.files(browser)
                _press(browser, "document-more")
                _press(browser, "document-menu-chunking")
                browser.wait_for("!!document.querySelector('[data-testid=field-chunk-size]')", "chunking form")
                assert not browser.evaluate("!!document.querySelector('[data-testid=field-pdf-backend] option[value=mistral]')")
            # A saved selection with nothing configured must fail typed, never fall back to the built-in parser.
            ok(api(ingress, "PATCH", route, owner.token, body={"parser_config": {"layout_recognize": "mistral"}}))
            assert start_parse(ingress, owner, dataset, [doc["id"]]).status_code == 200
            wait_run(ingress, owner, dataset, doc["id"], "4", timeout=120)
            assert chunk_texts(api, ingress, owner.token, dataset, doc["id"]) == []
            assert "model_unavailable" in str(doc_row(ingress, owner, dataset, doc["id"]))
            assert not [r for r in fake.requests if r.path in {"/v1/ocr", "/api/v2/ocr/jobs"}]
    finally:
        accounts.cleanup()


def test_another_workspaces_ocr_model_cannot_be_selected(ingress):
    accounts = AccountRegistry(BASE_URL)
    try:
        with running_stack_fake_provider() as fake:
            first = workspace(ingress, accounts, fake, "ocr-owner")
            composite = _save_ocr(ingress, first, fake, "Mistral", "mistral-ocr-2505")
            second = workspace(ingress, accounts, fake, "ocr-other")
            sent = len([r for r in fake.requests if r.path == "/v1/ocr"])
            dataset = ok(create(ingress, second))["id"]
            doc = upload_text(ingress, second, dataset, planted_pdf(), "scan.pdf", mime="application/pdf")
            route = f"/api/v1/datasets/{dataset}/documents/{doc['id']}"
            ok(api(ingress, "PATCH", route, second.token, body={"parser_config": {"layout_recognize": "mistral", "ocr_model": composite}}))
            assert start_parse(ingress, second, dataset, [doc["id"]]).status_code == 200
            wait_run(ingress, second, dataset, doc["id"], "4", timeout=120)
            assert len([r for r in fake.requests if r.path == "/v1/ocr"]) == sent  # the first workspace's key was never opened
            assert KEY not in json.dumps(doc_row(ingress, second, dataset, doc["id"]))
    finally:
        accounts.cleanup()


@pytest.mark.live_model
@pytest.mark.parametrize(("backend", "provider"), [("mistral", "Mistral"), ("paddleocr", "PaddleOCR")])
def test_real_provider_ocr_of_a_pdf_page(ingress, backend, provider):
    """Owned by plan 06-30 and NOT run in 06-27: it needs a real credential, the provider's real endpoint and an approved probe budget.

    It fails (never skips) when ``DEVRAG_LIVE_OCR_KEY`` or ``DEVRAG_LIVE_OCR_MODEL`` is absent. The key is read from the environment only.
    """
    import os

    from test.helpers.planted import PDF_FACTS

    key, model = os.environ.get("DEVRAG_LIVE_OCR_KEY", ""), os.environ.get("DEVRAG_LIVE_OCR_MODEL", "")
    assert key and model, "live OCR needs DEVRAG_LIVE_OCR_KEY and DEVRAG_LIVE_OCR_MODEL (user credentials and an approved probe budget)"
    accounts = AccountRegistry(BASE_URL)
    try:
        with running_stack_fake_provider() as fake:
            owner = workspace(ingress, accounts, fake, f"live-{backend}")
            ok(api(ingress, "PUT", PROVIDERS, owner.token, body={"provider": provider, "api_key": key, "models": [{"name": model, "type": "ocr"}]}))
            dataset = ok(create(ingress, owner))["id"]
            doc = upload_text(ingress, owner, dataset, planted_pdf(), "live.pdf", mime="application/pdf")
            route = f"/api/v1/datasets/{dataset}/documents/{doc['id']}"
            ok(api(ingress, "PATCH", route, owner.token, body={"parser_config": {"layout_recognize": backend, "ocr_model": f"{model}@{provider}"}}))
            assert start_parse(ingress, owner, dataset, [doc["id"]]).status_code == 200
            wait_run(ingress, owner, dataset, doc["id"], "3", timeout=300)
            text = "\n".join(chunk["text"] for chunk in chunk_texts(api, ingress, owner.token, dataset, doc["id"]))
            assert PDF_FACTS[1].token in text
    finally:
        accounts.cleanup()
