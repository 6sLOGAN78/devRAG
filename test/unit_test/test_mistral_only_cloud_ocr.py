"""Mistral is the only cloud OCR service (R-259). Tencent, SoMark and hosted PaddleOCR were removed with everything that existed only for them."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import httpx
import pytest

from api.db.services.parser_config import PDF_BACKENDS, validate_parser_config
from api.db.services.service_errors import ServiceError
from common.settings import DeepDocSettings
from rag.llm import PROVIDER_SPECS, UnknownProvider, resolve_provider
from rag.parsers import pdf
from rag.parsers.deepdoc_client import DeepDocClient, NativeUnavailable
from rag.parsers.pdf import OCR_BACKENDS
from rag.parsers.types import OPERATOR_PDF_BACKENDS, ParseReport, SourceFile
from test.conftest import REPO_ROOT
from test.helpers.app import StubPrincipalResolver, memory_settings

pytestmark = pytest.mark.unit

SHIPPED = ("api", "rag", "deepdoc", "common", "conf", "docker", "web/src")
REMOVED = re.compile(r"tcadp|tencent|somark|paddleocr\b(?!-)|deepdoc-egress", re.IGNORECASE)


def test_mistral_is_the_only_ocr_provider():
    assert [spec.name for spec in PROVIDER_SPECS if "ocr" in spec.model_types] == ["Mistral"]
    assert OCR_BACKENDS == {"mistral"}
    with pytest.raises(UnknownProvider):
        resolve_provider("paddleocr")


@pytest.mark.parametrize("name", ["tcadp", "somark", "paddleocr"])
def test_a_removed_parser_cannot_be_chosen(name):
    with pytest.raises(ServiceError) as error:
        validate_parser_config({"layout_recognize": name})
    assert error.value.data == {"field": "layout_recognize"}


def test_the_remaining_parsers_are_unchanged():
    assert OPERATOR_PDF_BACKENDS == ("docling", "mineru", "opendataloader")
    assert PDF_BACKENDS == {"deepdoc", "docling", "mineru", "mistral", "opendataloader", "figure"}
    configured = DeepDocSettings(url="http://deepdoc:9390", docling_url="http://d", docling_version="1", mineru_url="http://m", mineru_version="2.0",
                                 opendataloader_url="http://o", opendataloader_version="2.6.0")
    assert configured.pdf_backends() == ("deepdoc", "figure", "docling", "mineru", "opendataloader")
    assert DeepDocSettings().pdf_backends() == ()


def test_no_shipped_file_names_a_removed_service():
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "--", *SHIPPED], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    files = [REPO_ROOT / name for name in listed if (REPO_ROOT / name).is_file()]
    assert len(files) > 200
    assert [str(f.relative_to(REPO_ROOT)) for f in files if REMOVED.search(f.read_text("utf-8", errors="ignore"))] == []


@pytest.mark.parametrize("name", ["tcadp", "somark", "paddleocr", "other"])
def test_a_stored_unknown_parser_sends_nothing_and_never_falls_back(name):
    """A row written before the removal, or by hand, fails; it is not quietly read by another parser."""
    source = SourceFile(Path("source.pdf"), ".pdf", 9)
    client = DeepDocClient(DeepDocSettings(url="http://deepdoc", api_token="x" * 24), transport=httpx.MockTransport(lambda _: pytest.fail("nothing may be sent")))
    with pytest.raises(NativeUnavailable):
        client.parse(source, ParseReport(), page_range=None, limits=None, parser_config={"layout_recognize": name})
    with pytest.raises(NativeUnavailable):
        pdf.parse(source, ParseReport(), parser_config={"layout_recognize": name})


async def test_the_parser_list_refuses_a_malformed_workspace_id():
    from api.apps import create_app

    resolver = StubPrincipalResolver()
    client = create_app(memory_settings(deepdoc=DeepDocSettings(url="http://deepdoc:9390")), principal_resolver=resolver).test_client()
    headers = {"Authorization": f"Bearer {resolver.token}"}
    assert (await client.get("/api/v1/parser-backends?tenant_id=nope", headers=headers)).status_code == 404
    listed = await client.get("/api/v1/parser-backends", headers=headers)
    assert (await listed.get_json())["data"]["available"] == ["deepdoc", "figure"]
