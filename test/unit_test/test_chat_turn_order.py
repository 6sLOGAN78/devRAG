"""Order of the guards in ``prepare_turn`` (audit R1 L-01); collaborators are stubbed, nothing touches a store."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.db.services import chat_turn_service as turns
from api.db.services.service_errors import Kind, ServiceError
from common.settings import ChatSettings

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
