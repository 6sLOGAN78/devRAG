"""Cited chat completion as one JSON answer or an SSE stream."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from quart import Blueprint, Response, current_app, g
from quart_schema import document_response, validate_request

from api.apps.service_errors import error_code_for, service_error_response
from api.apps.sse_frames import DONE, delta_frame, error_frame, final_frame
from api.db.services import chat_turn_service
from api.db.services.service_errors import Kind, ServiceError
from api.utils import reasons
from api.utils.api_utils import json_result
from api.utils.blocking import DB_EXECUTOR, PROVIDER_EXECUTOR, run_blocking
from common.settings import Settings

completion_bp = Blueprint("completion", __name__)
logger = logging.getLogger(__name__)
COMPLETIONS = "/api/v1/chat/completions"
_ID = r"^[0-9a-f]{32}$"
FINALISE_SECONDS = 30  # citation post-processing after the last token
PERSIST_SECONDS = 20
_LOCK_SECONDS = 10
# Quart cancels a body that outlives ``response.timeout``, which would store the turn as stopped. The provider stream has its own
# deadline, so the response also allows both lease renewals, post-processing, one save and one failed-save fallback (audit R1 L-04).
_AFTER_STREAM_SECONDS = 2 * _LOCK_SECONDS + FINALISE_SECONDS + 2 * PERSIST_SECONDS + 5


class CompletionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chat_id: str = Field(pattern=_ID)
    session_id: str | None = Field(default=None, pattern=_ID)
    message: str
    stream: bool = True
    tenant_id: str | None = Field(default=None, pattern=_ID)


class CompletionView(BaseModel):
    answer: str
    reference: dict[str, Any]
    session_id: str
    message_id: str
    usage: dict[str, Any]
    latency_ms: int
    finish: str
    empty: bool
    notice: dict[str, int]
    final: bool


class CompletionEnvelope(BaseModel):
    code: int
    message: str
    data: CompletionView


def _typed_stream_error(exc: Exception, plan: chat_turn_service.TurnPlan) -> ServiceError:
    if isinstance(exc, ServiceError):
        return exc
    if isinstance(exc, TimeoutError):
        return ServiceError(Kind.TIMEOUT, reasons.PROVIDER_TIMEOUT, "the provider did not answer in time")
    # Provider internals never reach the client or logs: only the exception type is recorded.
    logger.error("chat stream failed chat=%s session=%s error=%s", plan.chat_id, plan.session_id, type(exc).__name__)
    return ServiceError(Kind.BAD_GATEWAY, reasons.PROVIDER_UNREACHABLE, "the provider could not be reached")


async def _stream_body(
    plan: chat_turn_service.TurnPlan,
    first: tuple[str, str] | None,
    source: AsyncIterator[tuple[str, str]] | None,
    deadline: int,
) -> AsyncGenerator[bytes, None]:
    pieces: list[str] = []
    settled = False
    stream_expires_at = time.monotonic() + deadline - 0.25
    try:
        await run_blocking(DB_EXECUTOR, plan.lock.renew, timeout=_LOCK_SECONDS)
        if plan.empty:
            yield delta_frame(plan.session_id, plan.message_id, plan.empty_text)
        else:
            if first is not None:
                pieces.append(first[1])
                yield delta_frame(plan.session_id, plan.message_id, first[1])
            if source is not None:
                while True:
                    try:
                        _kind, piece = await asyncio.wait_for(anext(source), timeout=max(0.01, stream_expires_at - time.monotonic()))
                    except StopAsyncIteration:
                        break
                    pieces.append(piece)
                    yield delta_frame(plan.session_id, plan.message_id, piece)
        await run_blocking(DB_EXECUTOR, plan.lock.renew, timeout=_LOCK_SECONDS)
        final = await run_blocking(PROVIDER_EXECUTOR, chat_turn_service.finalise, plan, "".join(pieces), timeout=FINALISE_SECONDS)
        await run_blocking(DB_EXECUTOR, chat_turn_service.persist_complete, plan, final, timeout=PERSIST_SECONDS)
        settled = True
        yield final_frame(chat_turn_service.final_view(plan, final))
        yield DONE
    except Exception as exc:  # noqa: BLE001 - every failure ends the stream with one typed error frame
        typed = _typed_stream_error(exc, plan)
        try:
            await run_blocking(DB_EXECUTOR, chat_turn_service.persist_failed, plan, "".join(pieces), timeout=PERSIST_SECONDS)
        except Exception as store_exc:  # noqa: BLE001 - persist_failed releases the lock itself; the frame contract still holds
            logger.error("failed turn not stored chat=%s session=%s error=%s", plan.chat_id, plan.session_id, type(store_exc).__name__)
        settled = True
        yield error_frame(error_code_for(typed), typed.message, plan.session_id, plan.message_id, typed.reason)
        yield DONE
    finally:
        if source is not None:
            asyncio.create_task(source.aclose())
        if not settled:
            chat_turn_service.settle_abandoned(plan, "".join(pieces))


class _PrimedBody:
    """A stream body whose generator has already started (audit R1 H-01).

    Quart may drop a response without entering its body (a disconnect between the handler's return and the first send).
    An unstarted async generator runs no code when it is discarded, so its ``finally`` would never settle the turn. A
    started one is closed by asyncio's async-generator finaliser, which runs that ``finally``.
    """

    def __init__(self, head: bytes, body: AsyncGenerator[bytes, None]) -> None:
        self._head: bytes | None = head
        self._body = body

    def __aiter__(self) -> _PrimedBody:
        return self

    async def __anext__(self) -> bytes:
        if self._head is not None:
            head, self._head = self._head, None
            return head
        return await anext(self._body)

    async def aclose(self) -> None:
        await self._body.aclose()


async def _stream_response(settings: Settings, principal: Any, body: dict[str, Any]) -> Response:
    plan = await chat_turn_service.prepare_turn_async(settings, principal, body)
    source: AsyncIterator[tuple[str, str]] | None = None
    first: tuple[str, str] | None = None
    if not plan.empty:
        source = chat_turn_service.events(plan)
        try:
            first = await asyncio.wait_for(anext(source, None), timeout=settings.chat.stream_deadline_seconds)
        except Exception as exc:  # noqa: BLE001 - any provider failure is stored as failed and answered with its typed error
            await run_blocking(DB_EXECUTOR, chat_turn_service.persist_failed, plan, "", timeout=PERSIST_SECONDS)
            raise _typed_stream_error(exc, plan) from None
        except BaseException:
            chat_turn_service.settle_later(chat_turn_service.persist_partial, plan, "")
            raise
    stream = _stream_body(plan, first, source, settings.chat.stream_deadline_seconds)
    head = await anext(stream)  # arms the body's finally before Quart owns the response
    response = Response(
        _PrimedBody(head, stream),
        content_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
    response.timeout = settings.chat.stream_deadline_seconds + _AFTER_STREAM_SECONDS
    return response


@validate_request(CompletionBody)
@document_response(CompletionEnvelope, 200)
async def complete(data: CompletionBody) -> Response:
    try:
        settings: Settings = current_app.extensions["ragflow_settings"]
        principal = g.principal
        if data.stream:
            return await _stream_response(settings, principal, data.model_dump())
        view = await chat_turn_service.async_complete_turn(settings, principal, data.model_dump())
        return json_result(view)
    except ServiceError as exc:
        return service_error_response(exc)


completion_bp.add_url_rule(COMPLETIONS, endpoint="complete", view_func=complete, methods=["POST"])
