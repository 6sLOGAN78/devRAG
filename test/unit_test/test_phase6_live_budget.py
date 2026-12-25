"""Reserve before paid calls and refuse any request outside the tested scope."""
import base64
import json

import pytest

from test.helpers.phase6_live_budget import MODEL, RESERVATION, BudgetRefused, reserve, vision_request

pytestmark = pytest.mark.unit


def test_vision_and_parser_attempt_counts_are_bounded(tmp_path):
    ledger = tmp_path / "calls.jsonl"
    for _ in range(9):
        reserve(ledger, "vision", RESERVATION, MODEL)
    with pytest.raises(BudgetRefused):
        reserve(ledger, "vision", RESERVATION, MODEL)
    for _ in range(8):
        reserve(ledger, "parser", 0, "figure")
    with pytest.raises(BudgetRefused):
        reserve(ledger, "parser", 0, "figure")
    assert len(ledger.read_text().splitlines()) == 17


def test_spend_cap_is_shared(tmp_path):
    ledger = tmp_path / "calls.jsonl"
    reserve(ledger, "vision", 990_000_000, MODEL)
    with pytest.raises(BudgetRefused):
        reserve(ledger, "vision", RESERVATION, MODEL)
    assert json.loads(ledger.read_text())["amount"] == 990_000_000


def test_only_one_bounded_png_and_known_model():
    image = base64.b64encode(b"\x89PNG\r\n\x1a\nfixture").decode()
    msg = {"role": "user", "content": [{"type": "text", "text": "Describe this image"},
           {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image}}]}
    body = {"model": MODEL, "messages": [msg], "max_tokens": 256, "tools": [{"type": "web_search"}]}
    result = vision_request(body)
    assert "tools" not in result and result["provider"]["allow_fallbacks"] is False
    for change in ({"model": "other"}, {"max_tokens": 257}, {"stream": True}):
        with pytest.raises(BudgetRefused):
            vision_request({**body, **change})


def test_retained_reservations_restore_missing_local_ledger(tmp_path, monkeypatch):
    from test.helpers import phase6_live_budget as budget

    live = tmp_path / "live.jsonl"
    archive = tmp_path / "archive.jsonl"
    for _ in range(9):
        reserve(archive, "vision", RESERVATION, MODEL)
    monkeypatch.setattr(budget, "LEDGER", live)
    monkeypatch.setattr(budget, "RETAINED", archive)
    with pytest.raises(BudgetRefused):
        reserve(live, "vision", RESERVATION, MODEL)
    assert live.read_text() == archive.read_text()


def test_every_active_reservation_is_retained_before_returning(tmp_path, monkeypatch):
    from test.helpers import phase6_live_budget as budget

    live = tmp_path / "live.jsonl"
    archive = tmp_path / "archive.jsonl"
    monkeypatch.setattr(budget, "LEDGER", live)
    monkeypatch.setattr(budget, "RETAINED", archive)
    reserve(live, "vision", RESERVATION, MODEL)
    assert live.read_text() == archive.read_text()


def test_approval_requires_matching_model_and_price_limits():
    from test.helpers.phase6_live_budget import APPROVAL, check_approval

    approval = json.loads(APPROVAL.read_text())
    check_approval(approval)
    approval["model_candidate"]["max_prompt_usd_per_million"] = 0.17
    with pytest.raises(BudgetRefused):
        check_approval(approval)


def test_text_request_uses_same_price_cap_and_bounded_output():
    from test.helpers.phase6_live_budget import chat_request

    body = {"model": MODEL, "messages": [{"role": "user", "content": "fixture"}]}
    result = chat_request(body)
    assert result["max_tokens"] == 4096 and result["provider"]["allow_fallbacks"] is False
    with pytest.raises(BudgetRefused):
        chat_request({**body, "max_tokens": 4097})
    streamed = chat_request({**body, "stream": True, "stream_options": {"include_usage": False}})
    assert streamed["stream"] is True and streamed["stream_options"] == {"include_usage": True}


def test_embedding_request_limits_calls_and_batch_size(tmp_path):
    from test.helpers.phase6_live_budget import EMBED_MODEL, EMBED_RESERVATION, embedding_request

    body = {"model": EMBED_MODEL, "input": ["fixture"]}
    assert embedding_request(body)["provider"]["max_price"]["prompt"] == 0.012
    for inputs in (["fixture"] * 9, ["x" * 8193], [[1, 2]], []):
        with pytest.raises(BudgetRefused):
            embedding_request({**body, "input": inputs})
    ledger = tmp_path / "embedding.jsonl"
    for _ in range(12):
        reserve(ledger, "embedding", EMBED_RESERVATION, EMBED_MODEL)
    with pytest.raises(BudgetRefused):
        reserve(ledger, "embedding", EMBED_RESERVATION, EMBED_MODEL)


@pytest.mark.parametrize("payload", [b'{"error":{"message":"bad"}}', b'{"choices":[]}', b'[]', b'invalid'])
def test_malformed_provider_success_is_recorded_as_failure(tmp_path, monkeypatch, payload):
    import http.client
    from urllib.parse import urlsplit

    from test.helpers import phase6_live_budget as budget

    class InvalidProvider:
        status = 200

        def __init__(self, host, timeout):
            assert host == "openrouter.ai"

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return self

        def read(self, limit):
            return payload

        def close(self):
            pass

    monkeypatch.setattr(http.client, "HTTPSConnection", InvalidProvider)
    ledger = tmp_path / "test.jsonl"
    with budget.model_relay("fixture", "127.0.0.1", ledger) as (url, token):
        client = http.client.HTTPConnection("127.0.0.1", urlsplit(url).port, timeout=5)
        try:
            body = {"model": MODEL, "messages": [{"role": "user", "content": "fixture"}]}
            client.request("POST", "/v1/chat/completions", json.dumps(body), {"Authorization": "Bearer " + token})
            response = client.getresponse()
            assert response.status == 502
            response.read()
        finally:
            client.close()
    reservation, result = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert reservation["id"] == result["id"] and result["status"] == 502
