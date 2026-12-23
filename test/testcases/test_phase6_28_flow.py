"""Check saved cloud PDF backend selections in Chrome without a provider submission."""

import pytest

from rag.parsers.types import CLOUD_PDF_BACKENDS
from test.helpers.accounts import AccountRegistry
from test.helpers.chrome_cdp import ChromeSession
from test.helpers.fake_provider import running_stack_fake_provider
from test.helpers.ingest import doc_row, start_parse, upload_text
from test.helpers.planted import planted_pdf
from test.testcases.conftest import BASE_URL
from test.testcases.test_dataset_flow import create, workspace
from test.testcases.test_provider_flow import api, ok
from test.testcases.test_spa_browser import _set_viewport
from test.testcases.test_spa_ingestion_browser import Scene, _press

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("backend", ["tcadp", "somark"])
def test_saved_cloud_pdf_backend_matches_operator_availability(ingress, backend):
    assert_saved_pdf_backend(ingress, backend)


def assert_saved_pdf_backend(ingress, backend):
    accounts = AccountRegistry(BASE_URL)
    try:
        with running_stack_fake_provider() as fake:
            owner = workspace(ingress, accounts, fake, "cloud-pdf-settings")
            dataset = ok(create(ingress, owner))["id"]
            doc = upload_text(ingress, owner, dataset, planted_pdf(), "cloud-parser-source.pdf", mime="application/pdf")
            route = f"/api/v1/datasets/{dataset}/documents/{doc['id']}"
            ok(api(ingress, "PATCH", route, owner.token, body={"parser_config": {"layout_recognize": backend}}))
            assert ok(api(ingress, "GET", route, owner.token))["layout_recognize"] == backend
            names = ok(api(ingress, "GET", "/api/v1/parser-backends", owner.token))["available"]
            if backend in CLOUD_PDF_BACKENDS and backend not in names:
                started = start_parse(ingress, owner, dataset, [doc["id"]])
                assert started.status_code == 409 and started.json()["data"]["reason"] == "pdf_backend_not_allowed", started.text
                assert doc_row(ingress, owner, dataset, doc["id"])["run"] == "0"
            assert api(ingress, "GET", "/api/v1/parser-backends", owner.token, params={"tenant_id": "0" * 32}).status_code == 404
            expected = "false" if backend in names else "true"
            scene = Scene(ingress, owner, fake, dataset)
            with ChromeSession() as browser:
                _set_viewport(browser)
                scene.files(browser)
                _press(browser, "document-more")
                _press(browser, "document-menu-chunking")
                select = "document.querySelector('[data-testid=field-pdf-backend]')"
                browser.wait_for(f"{select}?.value === '{backend}' && {select}.selectedOptions[0]?.disabled === {expected}",
                                 "saved cloud backend matches operator configuration")
    finally:
        accounts.cleanup()
