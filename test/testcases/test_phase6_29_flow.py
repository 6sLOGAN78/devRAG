"""Check saved OpenDataLoader and figure choices in the real browser."""

import pytest

from test.helpers.accounts import AccountRegistry
from test.helpers.chrome_cdp import ChromeSession
from test.helpers.fake_provider import running_stack_fake_provider
from test.helpers.ingest import chunk_texts, start_parse, upload_text, wait_run
from test.testcases.conftest import BASE_URL
from test.testcases.test_dataset_flow import create, workspace
from test.testcases.test_phase6_28_flow import assert_saved_pdf_backend
from test.testcases.test_provider_flow import api, ok
from test.testcases.test_spa_browser import _set_viewport
from test.testcases.test_spa_chat_browser import choose
from test.testcases.test_spa_ingestion_browser import Scene, _press

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("backend", ["opendataloader", "figure"])
def test_saved_rich_pdf_backend_matches_operator_availability(ingress, backend):
    assert_saved_pdf_backend(ingress, backend)


def test_figure_captions_are_indexed_with_their_owned_pdf_asset(ingress, repo_root):
    accounts = AccountRegistry(BASE_URL)
    try:
        with running_stack_fake_provider() as fake:
            owner = workspace(ingress, accounts, fake, "figure-caption")
            ok(api(ingress, "POST", "/api/v1/providers/openai-compatible/instances", owner.token, body={
                "tenant_id": owner.tenant_id, "instance_name": "default", "models": [{"name": "fake-vision", "type": "vision"}],
            }))
            dataset = ok(create(ingress, owner))["id"]
            source = repo_root / "test/fixtures/phase6/figures-mixed.pdf"
            doc = upload_text(ingress, owner, dataset, source.read_bytes(), source.name, mime="application/pdf")
            route = f"/api/v1/datasets/{dataset}/documents/{doc['id']}"
            scene = Scene(ingress, owner, fake, dataset)
            model = "fake-vision@OpenAI-API-Compatible"
            with ChromeSession() as browser:
                _set_viewport(browser)
                scene.files(browser)
                _press(browser, "document-more")
                _press(browser, "document-menu-chunking")
                browser.wait_for("!!document.querySelector('[data-testid=field-pdf-backend] option[value=figure]')", "figure choice available")
                choose(browser, "field-pdf-backend", "figure")
                browser.wait_for(f'!!document.querySelector(\'[data-testid="field-image-model"] option[value="{model}"]\')', "vision model available")
                choose(browser, "field-image-model", model)
                _press(browser, "chunk-method-submit")
                browser.wait_for("!document.querySelector('[data-testid=chunk-method-dialog]')", "figure choice saved")
            selection = ok(api(ingress, "GET", route, owner.token))
            assert selection["layout_recognize"] == "figure" and selection["image_model"] == model
            assert start_parse(ingress, owner, dataset, [doc["id"]]).status_code == 200
            wait_run(ingress, owner, dataset, doc["id"], "3", timeout=150)
            chunks = chunk_texts(api, ingress, owner.token, dataset, doc["id"])
            caption = next(c for c in chunks if "52 metres" in c["text"] and "73 units" in c["text"])
            assert any(pos["page"] == 2 for pos in caption["positions"])
            assets = ok(api(ingress, "GET", route, owner.token))["assets"]
            asset = next(a for a in assets if a["page"] == 2 and "52 metres" in a["caption"])
            image = api(ingress, "GET", f"/api/v1/documents/images/{asset['id']}", owner.token)
            assert image.status_code == 200 and image.content.startswith(b"\x89PNG\r\n\x1a\n")
    finally:
        accounts.cleanup()
