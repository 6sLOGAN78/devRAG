"""The operator-billed PDF services are off for every workspace the operator has not listed (R-271)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from common.ingest_codes import PLAIN_MESSAGES, is_terminal
from common.settings import ConfigError, DeepDocSettings, _parse_deepdoc
from rag.parsers.types import CLOUD_PDF_BACKENDS
from test.helpers.app import STUB_PRINCIPAL, StubPrincipalResolver, memory_settings

pytestmark = pytest.mark.unit

ALLOWED, OTHER = "a" * 32, "b" * 32
CONFIGURED = DeepDocSettings(
    url="http://deepdoc:9390", api_token="unit-only-operator-token-000000", docling_url="https://docling.example", docling_version="1.0.0",
    tcadp_url="https://tcadp.example", tcadp_version="2024-05-22", tcadp_region="ap-jakarta", somark_url="https://somark.example", somark_version="v1",
)


def _section(**extra):
    return {"deepdoc": {"url": "http://deepdoc:9390", "api_token": "unit-only-operator-token-000000", **extra}}


def test_configured_paid_services_are_off_until_a_workspace_is_listed():
    assert CONFIGURED.pdf_backends_for(ALLOWED) == ("deepdoc", "figure", "docling")
    for backend in CLOUD_PDF_BACKENDS:
        assert not CONFIGURED.pdf_backend_allowed(backend, ALLOWED)
    for free in ("deepdoc", "figure", "docling", "mineru", "opendataloader", "paddleocr", "mistral", None):
        assert CONFIGURED.pdf_backend_allowed(free, OTHER)


def test_each_paid_service_has_its_own_list():
    settings = replace(CONFIGURED, tcadp_tenants=(ALLOWED,))
    assert settings.pdf_backends_for(ALLOWED) == ("deepdoc", "figure", "docling", "tcadp")
    assert settings.pdf_backends_for(OTHER) == ("deepdoc", "figure", "docling")
    assert not settings.pdf_backend_allowed("somark", ALLOWED)


def test_a_listed_workspace_still_needs_a_configured_service():
    settings = DeepDocSettings(url="http://deepdoc:9390", tcadp_tenants=(ALLOWED,), somark_tenants=(ALLOWED,))
    assert settings.pdf_backends_for(ALLOWED) == ("deepdoc", "figure")


def test_the_lists_are_read_from_comma_separated_ids():
    parsed = _parse_deepdoc(_section(tcadp_tenants=f" {ALLOWED}, {OTHER} ,{ALLOWED}", somark_tenants=""))
    assert parsed.tcadp_tenants == (ALLOWED, OTHER) and parsed.somark_tenants == ()


@pytest.mark.parametrize("value", ["*", "all", "a" * 31, "A" * 32, f"{ALLOWED},", f"{ALLOWED} {OTHER}"])
def test_a_malformed_list_stops_startup_without_echoing_it(value):
    with pytest.raises(ConfigError) as error:
        _parse_deepdoc(_section(somark_tenants=value))
    assert str(error.value) == "invalid value for config key: deepdoc.somark_tenants"


def test_the_refusal_is_terminal_and_has_a_sentence():
    assert is_terminal("pdf_backend_not_allowed")
    assert "workspace" in PLAIN_MESSAGES["pdf_backend_not_allowed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("listed", [True, False])
async def test_the_route_offers_a_paid_service_only_to_a_listed_workspace(listed):
    from api.apps import create_app

    resolver = StubPrincipalResolver()
    tenants = (STUB_PRINCIPAL.tenant_id if listed else OTHER,)
    client = create_app(memory_settings(deepdoc=replace(CONFIGURED, somark_tenants=tenants)), principal_resolver=resolver).test_client()
    answer = await client.get("/api/v1/parser-backends", headers={"Authorization": f"Bearer {resolver.token}"})
    assert answer.status_code == 200
    body = await answer.get_data(as_text=True)
    assert ("somark" in (await answer.get_json())["data"]["available"]) is listed
    assert "tcadp" not in body and OTHER not in body and "example" not in body


@pytest.mark.asyncio
async def test_the_route_refuses_a_malformed_workspace_id():
    from api.apps import create_app

    resolver = StubPrincipalResolver()
    client = create_app(memory_settings(deepdoc=CONFIGURED), principal_resolver=resolver).test_client()
    answer = await client.get("/api/v1/parser-backends?tenant_id=nope", headers={"Authorization": f"Bearer {resolver.token}"})
    assert answer.status_code == 404
