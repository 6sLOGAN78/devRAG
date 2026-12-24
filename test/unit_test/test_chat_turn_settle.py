"""One turn is settled once, with the right finish, and its stream always ends properly (audit R1 L-03, L-04, L-06)."""
from __future__ import annotations

import asyncio
import threading
import time
from types import SimpleNamespace

import pytest

from api.apps.restful_apis import completion_api
from api.apps.sse_frames import DONE
from api.db.services import chat_turn_service as turns
from api.db.services.service_errors import Kind, ServiceError
from common.settings import ChatSettings
from rag.llm.stream import Usage
from rag.prompts.generator import Prompt
from test.helpers.wait import wait_until

pytestmark = pytest.mark.unit


class Lock:
    def __init__(self) -> None:
        self.released = 0

    def renew(self) -> None:
        pass

    def release(self) -> None:
        self.released += 1


class Store:
    """The conversation row: every write is kept in order. ``gone`` is a session deleted during the turn."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.saved: list[dict] = []
        self.counted: list[int] = []
        self.gone = False
        self.entered, self.hold = threading.Event(), None
        self.fail_next: Exception | None = None
        monkeypatch.setattr(turns.conversation_service, "replace_assistant_message", self._replace)
        monkeypatch.setattr(turns.conversation_service, "append_assistant_message", self._append)
        monkeypatch.setattr(turns.tenant_llm_service, "add_used_tokens", lambda _t, _p, _m, total: self.counted.append(total))

    def _replace(self, *_args: object) -> None:
        raise ServiceError(Kind.NOT_FOUND, "session_not_found", "not found")

    def _append(self, _session: str, message: dict) -> None:
        self.entered.set()
        if self.hold is not None:
            self.hold.wait(5)
        if self.fail_next is not None:
            failure, self.fail_next = self.fail_next, None
            raise failure
        if self.gone:
            raise ServiceError(Kind.NOT_FOUND, "session_not_found", "not found")
        self.saved.append(message)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Store:
    return Store(monkeypatch)


def _plan(*, empty: bool = False, reported: Usage | None = None) -> turns.TurnPlan:
    bundle = None if empty else SimpleNamespace(provider="p", model="m", last_usage=reported)
    return turns.TurnPlan("c" * 32, "s" * 32, "m" * 32, "t" * 32, "u" * 32, (), empty, "Nothing found.", (), Prompt("", []), {}, bundle,
                          Lock(), time.monotonic(), {}, None, SimpleNamespace(chat=ChatSettings()))


async def _pieces(*texts: str):
    for text in texts:
        yield "delta", text


def test_a_late_failure_does_not_replace_the_answer_being_saved(store: Store) -> None:
    plan = _plan()
    store.hold = threading.Event()
    writer = threading.Thread(target=turns.persist_complete, args=(plan, turns.finalise(plan, "The full answer.")))
    writer.start()
    assert store.entered.wait(5)
    turns.persist_failed(plan, "The full")  # the save outlived its deadline
    turns.persist_partial(plan, "The full")  # and the reader left
    assert plan.lock.released == 0, "the lock stays with the write in progress"
    store.hold.set()
    writer.join(5)
    assert [(m["finish"], m["content"]) for m in store.saved] == [("complete", "The full answer.")]
    assert store.counted == [] and plan.lock.released == 1


def test_a_failed_save_can_still_be_settled_as_failed(store: Store) -> None:
    plan = _plan()
    store.fail_next = RuntimeError("deadlock")
    with pytest.raises(RuntimeError):
        turns.persist_complete(plan, turns.finalise(plan, "answer"))
    turns.persist_failed(plan, "answer")
    assert [m["finish"] for m in store.saved] == ["failed"]


def test_a_stop_after_the_provider_reported_usage_does_not_count_it_twice(store: Store) -> None:
    plan = _plan(reported=Usage(7, 3, 10, False))
    turns.persist_partial(plan, "answer")
    assert store.counted == [] and store.saved[0]["usage"]["total"] == 10
    other = _plan()
    turns.persist_partial(other, "answer")
    assert len(store.counted) == 1


@pytest.mark.asyncio
async def test_leaving_after_the_empty_response_keeps_its_text(store: Store) -> None:
    plan = _plan(empty=True)
    body = completion_api._stream_body(plan, None, None, 30)
    assert b"Nothing found." in await anext(body)
    await body.aclose()
    saved = await asyncio.to_thread(wait_until, lambda: store.saved, timeout=5, interval=0.01)
    assert (saved[0]["content"], saved[0]["finish"], saved[0]["empty"], saved[0]["usage"]["total"]) == ("Nothing found.", "complete", True, 0)


@pytest.mark.asyncio
async def test_an_unexpected_error_before_the_first_token_is_stored_as_failed(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    plan = _plan()

    async def prepared(*_args: object) -> turns.TurnPlan:
        return plan

    async def broken(_plan: object):
        raise RuntimeError("driver bug")
        yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(turns, "prepare_turn_async", prepared)
    monkeypatch.setattr(turns, "events", broken)
    with pytest.raises(ServiceError) as caught:
        await completion_api._stream_response(plan.settings, None, {})
    assert caught.value.kind is Kind.BAD_GATEWAY
    assert [m["finish"] for m in store.saved] == ["failed"] and store.counted == []


@pytest.mark.asyncio
async def test_the_response_outlives_the_provider_deadline_by_the_time_needed_to_save(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    plan = _plan()

    async def prepared(*_args: object) -> turns.TurnPlan:
        return plan

    monkeypatch.setattr(turns, "prepare_turn_async", prepared)
    monkeypatch.setattr(turns, "events", lambda _plan: _pieces("hi"))
    response = await completion_api._stream_response(plan.settings, None, {})
    assert response.timeout >= plan.settings.chat.stream_deadline_seconds + completion_api.FINALISE_SECONDS + 2 * completion_api.PERSIST_SECONDS
    async for _ in response.response:
        pass


@pytest.mark.asyncio
async def test_deleting_the_session_during_the_turn_ends_the_stream_normally(store: Store, caplog: pytest.LogCaptureFixture) -> None:
    store.gone = True
    plan = _plan()
    with caplog.at_level("ERROR"):
        frames = [frame async for frame in completion_api._stream_body(plan, None, _pieces("hi"), 30)]
    assert b'"reason"' in frames[-2] and b"session_not_found" in frames[-2] and frames[-1] == DONE
    assert plan.lock.released >= 1 and store.saved == []
    assert not [r for r in caplog.records if "not stored" in r.getMessage()], "a deleted session is not a storage error"
