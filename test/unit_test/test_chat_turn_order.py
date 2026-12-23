"""Order of the guards in ``prepare_turn`` (audit R1 L-01); collaborators are stubbed, nothing touches a store."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.db.services import chat_turn_service as turns
from api.db.services.service_errors import Kind, ServiceError
from common.settings import ChatSettings
from test.helpers.wait import wait_until

pytestmark = pytest.mark.unit
CHAT = "a" * 32


def test_rate_guard_refuses_before_a_session_is_created(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    binding = SimpleNamespace(assistant=SimpleNamespace(kb_ids=[]), tenant_id="t" * 32, usable_dataset_ids=[])

    def limited(*_args: object) -> None:
        calls.append("rate")
        raise ServiceError(Kind.RATE_LIMITED, "rate_limited", "chat rate limit reached", retry_after=5)

    monkeypatch.setattr(turns.dialog_service, "resolve_for_chat", lambda *_a: binding)
    monkeypatch.setattr(turns.conversation_service, "chat_rate_guard", limited)
    monkeypatch.setattr(turns.conversation_service, "create_session", lambda *_a: calls.append("create") or {"id": "s" * 32})
    monkeypatch.setattr(turns.conversation_service, "acquire_turn", lambda *_a: calls.append("lock"))
    principal = SimpleNamespace(user_id="u" * 32)
    with pytest.raises(ServiceError) as caught:
        turns.prepare_turn(SimpleNamespace(chat=ChatSettings()), principal, {"chat_id": CHAT, "message": "hello"})
    assert caught.value.reason == "rate_limited"
    assert calls == ["rate"]


def test_background_settle_failure_is_logged_by_type(caplog: pytest.LogCaptureFixture) -> None:
    """Audit R1 L-02: a stopped-answer save that fails is logged (exception type and ids only), not silently dropped."""
    plan = SimpleNamespace(chat_id="c" * 32, session_id="s" * 32)

    def failing_persist(*_args: object) -> None:
        raise ServiceError(Kind.NOT_FOUND, "session_not_found", "secret detail")

    def logged() -> list[str]:
        return [r.getMessage() for r in caplog.records if "turn settle failed" in r.getMessage()]

    with caplog.at_level("ERROR", logger=turns.logger.name):
        turns.settle_later(failing_persist, plan, "partial")
        (message,) = wait_until(logged, timeout=5, interval=0.01)
    assert "c" * 32 in message and "s" * 32 in message and "step=failing_persist" in message and "error=ServiceError" in message
    assert "secret detail" not in message
