"""Exercise a cited answer backed by real DeepDoc OCR in Chrome."""

from io import BytesIO

import pytest
from PIL import Image

from test.helpers.accounts import AccountRegistry
from test.helpers.chrome_cdp import ChromeSession
from test.helpers.fake_provider import running_stack_fake_provider
from test.helpers.ingest import wait_run
from test.testcases.conftest import BASE_URL
from test.testcases.test_chat_flow import assistant
from test.testcases.test_dataset_flow import create, workspace
from test.testcases.test_provider_flow import api, ok
from test.testcases.test_spa_browser import _by_id, _set_viewport
from test.testcases.test_spa_chat_browser import answer_text, completed, open_first_citation, question
from test.testcases.test_spa_ingestion_browser import Scene, _assert_box_inside_image, _press

pytestmark = pytest.mark.e2e


def test_scanned_pdf_citation_opens_the_original_ocr_page(ingress, repo_root):
    filename = "lighthouse-scan.pdf"
    buffer = BytesIO()
    with Image.open(repo_root / "test/fixtures/phase6/ocr-planted.png") as fixture:
        scan = fixture.convert("RGB")
        blank = Image.new("RGB", scan.size, "white")
        blank.save(buffer, "PDF", resolution=144, save_all=True, append_images=[scan])

    accounts = AccountRegistry(BASE_URL)
    try:
        with running_stack_fake_provider() as provider:
            owner = workspace(ingress, accounts, provider, "scancite")
            dataset = ok(create(ingress, owner))["id"]
            scene = Scene(ingress, owner, provider, dataset)
            document = scene.add(buffer.getvalue(), filename, mime="application/pdf")
            ok(api(ingress, "PATCH", f"/api/v1/datasets/{dataset}/documents/{document}", owner.token,
                   body={"parser_config": {"pages": [[2, 2]]}}))
            chat = assistant(ingress, owner, dataset_ids=[dataset], vector_similarity_weight=0, similarity_threshold=0)

            with ChromeSession() as browser:
                _set_viewport(browser)
                scene.files(browser)
                _press(browser, "document-parse")
                wait_run(ingress, owner, dataset, document, "3", timeout=120)

                provider.chat_pieces = ("The lighthouse is 52 metres tall. ", "##0$$")
                chat_calls_before = len(provider.chat_requests())
                scene.open(browser, f"/chats?chat={chat['id']}", "chat-input")
                question(browser, "What is the height of the lighthouse?")
                completed(browser)
                assert "52 metres" in answer_text(browser)
                chat_requests = provider.chat_requests()[chat_calls_before:]
                assert len(chat_requests) == 1
                context = " ".join(message["content"] for message in chat_requests[0]["messages"]).upper()
                assert "LIGHTHOUSE HEIGHT 52" in context

                open_first_citation(browser)
                assert browser.evaluate(f"{_by_id('source-document')}.textContent") == filename
                assert "LIGHTHOUSE HEIGHT 52" in browser.evaluate(f"{_by_id('source-passage')}.textContent").upper()
                browser.wait_for(
                    f"{_by_id('preview-caption')}?.textContent === 'Page 2 of 2' && "
                    f"{_by_id('preview-image')}?.naturalWidth > 0 && {_by_id('preview-box')} !== null",
                    "scanned source page and OCR highlight",
                )
                _assert_box_inside_image(browser)
    finally:
        accounts.cleanup()
