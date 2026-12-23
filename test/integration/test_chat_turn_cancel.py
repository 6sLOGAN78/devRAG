"""A Stop or disconnect at any stage of a turn releases the session lock and stores a reply (audit R1 H-01)."""
# ruff: noqa: F401, F811 -- imported fixtures are discovered by pytest and shadowed by test parameters.
from __future__ import annotations

import asyncio
import gc
import json
import threading

import pytest

from api.db.services import chat_turn_service, conversation_service
from test.helpers.wait import wait_until
from test.integration.test_chat_turn_service import fake, new_chat, registry, world  # noqa: F401 -- fixture imports
from test.integration.test_completion_stream_app import COMPLETIONS, _app
from test.integration.test_knowledgebase_service import principal_of
from test.integration.test_upload_service import _bound_database  # noqa: F401

pytestmark = pytest.mark.integration


class GatedRetrieval:
    """Holds ``retrieve_for_chat`` inside the worker thread until the test releases it."""

    def __init__(self, real) -> None:
        self.real, self.entered, self.release = real, threading.Event(), threading.Event()

    def __call__(self, *args, **kwargs):
        self.entered.set()
        if not self.release.wait(timeout=20):
            raise TimeoutError("test retrieval was not released")
        return self.real(*args, **kwargs)


def _stopped(principal, chat: str, session_id: str):
    def check() -> dict | None:
        messages = conversation_service.get_session(principal, chat, session_id)["messages"]
        return messages[-1] if messages and messages[-1]["role"] == "assistant" and messages[-1]["finish"] == "stopped" else None
    return check


def _lock_is_free(settings, session_id: str) -> bool:
    try:
        lock = conversation_service.acquire_turn(settings, session_id)
    except conversation_service.ServiceError as exc:
        assert exc.reason == "turn_in_progress"
        return False
    lock.release()
    return True


async def _disconnect_during_retrieval(world, monkeypatch, *, stream: bool) -> None:
    chat = new_chat(world)
    principal = principal_of(world.owner)
    session_id = conversation_service.create_session(principal, chat, "stop during retrieval")["id"]
    gate = GatedRetrieval(chat_turn_service.retrieval_service.retrieve_for_chat)
    monkeypatch.setattr(chat_turn_service.retrieval_service, "retrieve_for_chat", gate)
    app, token = _app(world, principal)
    body = json.dumps({"chat_id": chat, "session_id": session_id, "message": "where is the planted fact?", "stream": stream}).encode()
    try:
        async with app.test_client().request(COMPLETIONS, method="POST", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}) as conn:
            await conn.send(body)
            await conn.send_complete()
            assert await asyncio.to_thread(gate.entered.wait, 10)
            await conn.disconnect()
        gate.release.set()  # the worker finishes retrieval after the request task is already cancelled
        saved = await asyncio.to_thread(wait_until, _stopped(principal, chat, session_id), timeout=10, interval=0.1)
        assert saved["content"] == "" and saved["usage"]["total"] == 0
        assert await asyncio.to_thread(wait_until, lambda: _lock_is_free(world.embed_settings, session_id), timeout=10, interval=0.1)
    finally:
        gate.release.set()


@pytest.mark.asyncio
async def test_stream_stop_during_retrieval_releases_lock_and_stores_stopped(world, monkeypatch) -> None:
    await _disconnect_during_retrieval(world, monkeypatch, stream=True)


@pytest.mark.asyncio
async def test_nonstream_disconnect_during_retrieval_releases_lock_and_stores_stopped(world, monkeypatch) -> None:
    await _disconnect_during_retrieval(world, monkeypatch, stream=False)


@pytest.mark.asyncio
async def test_unstarted_stream_body_still_settles_the_turn(world, fake) -> None:
    """A disconnect after the handler returns but before Quart enters the body must not strand the plan."""
    from api.apps.restful_apis import completion_api

    fake.reset()
    fake.chat_mode = "marker"
    chat = new_chat(world, bound=False)
    principal = principal_of(world.owner)
    session_id = conversation_service.create_session(principal, chat, "never read")["id"]
    body = {"chat_id": chat, "session_id": session_id, "message": "hello", "stream": True, "tenant_id": None}
    response = await completion_api._stream_response(world.embed_settings, principal, body)
    assert response.status_code == 200
    del response  # Quart never iterates or closes the body
    gc.collect()
    saved = await asyncio.to_thread(wait_until, _stopped(principal, chat, session_id), timeout=10, interval=0.1)
    assert saved["finish"] == "stopped"
    assert await asyncio.to_thread(wait_until, lambda: _lock_is_free(world.embed_settings, session_id), timeout=10, interval=0.1)


@pytest.mark.asyncio
async def test_failing_post_processing_still_ends_stream_and_releases_lock(world, fake, monkeypatch) -> None:
    """Audit R1 M-01: an exception in post-processing must not skip the error frame, [DONE] or the lock release."""
    from test.integration.test_completion_stream_app import DONE, _data, _next_frame

    def broken(*_args, **_kwargs):
        raise ValueError("post-processing failed")

    fake.reset()
    fake.chat_mode = "marker"
    chat = new_chat(world, bound=False)
    principal = principal_of(world.owner)
    # Warm the chat SDK first: a cold import can outlast the per-frame wait.
    warm = await asyncio.to_thread(chat_turn_service.complete_turn, world.embed_settings, principal, {"chat_id": chat, "message": "warmup"})
    session_id = warm["session_id"]
    monkeypatch.setattr(chat_turn_service, "canonicalise", broken)
    app, token = _app(world, principal)
    body = json.dumps({"chat_id": chat, "session_id": session_id, "message": "hello", "stream": True}).encode()
    frames: list[bytes] = []
    async with app.test_client().request(COMPLETIONS, method="POST", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}) as conn:
        await conn.send(body)
        await conn.send_complete()
        while not frames or frames[-1] != DONE:
            frames.append(await _next_frame(conn))
    error = _data(frames[-2])
    assert error["code"] != 0 and error["data"]["reason"] == "provider_unreachable"
    assert await asyncio.to_thread(wait_until, lambda: _lock_is_free(world.embed_settings, session_id), timeout=10, interval=0.1)
