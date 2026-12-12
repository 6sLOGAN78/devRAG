"""The workflow completions entry point, shared by JSON and SSE clients."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any

from pydantic import BaseModel, ConfigDict
from quart import Blueprint, Response, current_app, g, request
from quart_schema import document_response, validate_request

from api.apps.service_errors import service_error_response
from api.apps.sse_frames import DONE, frame
from api.db.services import agent_run_service
from api.db.services.service_errors import Kind, ServiceError
from api.utils.api_utils import json_result
from api.utils.blocking import DB_EXECUTOR, run_blocking
from common.settings import Settings

agent_completion_bp = Blueprint("agent_completions", __name__)
_PATH = "/api/v1/agents/chat/completions"


class AgentCompletionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str
    message: str
    session_id: str | None = None
    stream: bool = True


class AgentRunEvent(BaseModel):
    type: str
    session_id: str
    message_id: str
    created_at: int
    data: dict[str, Any]


class AgentRunEnvelope(BaseModel):
    code: int
    message: str
    data: AgentRunEvent


@agent_completion_bp.before_request
async def cap_body() -> None:
    request.body.cap(64 * 1024)


async def _stream(turn: agent_run_service.AgentTurn) -> AsyncIterator[bytes]:
    async with aclosing(agent_run_service.events(turn)) as events:
        async for event in events:
            yield frame(event)
    yield DONE


@agent_completion_bp.post(_PATH)
@validate_request(AgentCompletionBody)
@document_response(AgentRunEnvelope, 200)
async def complete_agent(data: AgentCompletionBody) -> Response:
    settings: Settings = current_app.extensions["ragflow_settings"]
    try:
        turn = await run_blocking(DB_EXECUTOR, agent_run_service.prepare, settings, g.principal, data.agent_id, data.message, data.session_id, timeout=20.0)
        if data.stream:
            response = Response(
                _stream(turn),
                content_type="text/event-stream; charset=utf-8",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
            response.timeout = settings.chat.stream_deadline_seconds + 25
            return response
        async with aclosing(agent_run_service.events(turn)) as events:
            async for event in events:
                if event["type"] == "workflow_finished":
                    details = event["data"]
                    if details["status"] == "failed":
                        raise ServiceError(Kind(details["error_kind"]), details["reason"], "workflow execution failed")
                    return json_result(event)
        raise ServiceError(Kind.UNAVAILABLE, "workflow_failed", "workflow execution failed")
    except ServiceError as exc:
        return service_error_response(exc)
