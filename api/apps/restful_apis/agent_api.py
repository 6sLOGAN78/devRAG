"""Agent drafts and per-user sessions."""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from quart import Blueprint, Response, g, request
from quart_schema import document_response, validate_request

from api.apps.service_errors import service_error_response
from api.db.services import agent_session_service, canvas_service
from api.db.services.canvas_service import AgentDraft
from api.db.services.dialog_rules import is_id
from api.db.services.service_errors import Kind, ServiceError
from api.utils.api_utils import json_result
from api.utils.blocking import DB_EXECUTOR, run_blocking

agent_bp = Blueprint("agents", __name__)
AGENTS = "/api/v1/agents"
AGENT = AGENTS + "/<agent_id>"
SESSIONS = AGENT + "/sessions"
SESSION = SESSIONS + "/<session_id>"
_NUMBER = re.compile(r"[0-9]{1,9}")


class DraftFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    permission: Literal["me", "team"] | None = None
    dsl: dict[str, Any] | str | None = None


class CreateAgentBody(DraftFields):
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=4000)
    permission: Literal["me", "team"] = "me"
    tenant_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class UpdateAgentBody(DraftFields):
    revision: int = Field(ge=1, strict=True)


class AgentView(BaseModel):
    id: str
    tenant_id: str
    title: str
    description: str
    permission: Literal["me", "team"]
    revision: int
    version_id: str
    update_time: int


class AgentDetail(AgentView):
    dsl: dict[str, Any]


class SessionDetail(BaseModel):
    id: str
    agent_id: str
    name: str
    version_id: str | None
    update_time: int


class Page[T](BaseModel):
    items: list[T]
    total: int


class Envelope[T](BaseModel):
    code: int
    message: str
    data: T


class SessionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=255)


class BulkDeleteSessions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[str] = Field(min_length=1, max_length=100)


class DeletedCanvas(BaseModel):
    deleted: str


class DeletedSessions(BaseModel):
    deleted: int


@agent_bp.before_request
async def cap_body() -> None:
    if request.method in {"POST", "PUT", "DELETE"}:
        request.body.cap(2 * 1024 * 1024)


async def _call(service: Callable[..., Any], *args: Any) -> Response:
    try:
        return json_result(await run_blocking(DB_EXECUTOR, service, g.principal, *args, timeout=20.0))
    except ServiceError as exc:
        return service_error_response(exc)


def _integer(name: str, default: int, high: int) -> int:
    raw = request.args.get(name)
    if raw is None:
        return default
    if _NUMBER.fullmatch(raw) is None or not 1 <= int(raw) <= high:
        raise ServiceError(Kind.INVALID, "fields_invalid", f"{name} must be an integer from 1 to {high}")
    return int(raw)


def _page() -> tuple[int, int]:
    return _integer("page", 1, 1_000_000), _integer("page_size", 20, 100)


@agent_bp.post(AGENTS)
@validate_request(CreateAgentBody)
@document_response(Envelope[AgentDetail], 200)
async def create_agent(data: CreateAgentBody) -> Response:
    draft = AgentDraft(data.title, data.description, data.permission, data.dsl)
    return await _call(canvas_service.create_agent, data.tenant_id, draft)


@agent_bp.get(AGENTS)
@document_response(Envelope[Page[AgentView]], 200)
async def list_agents() -> Response:
    try:
        tenant_id = request.args.get("tenant_id")
        keywords = request.args.get("keywords", "").strip()
        if len(keywords) > 255 or (tenant_id is not None and not is_id(tenant_id)):
            raise ServiceError(Kind.INVALID, "fields_invalid", "invalid workspace or keywords")
        return await _call(canvas_service.list_agents, tenant_id, keywords, *_page())
    except ServiceError as exc:
        return service_error_response(exc)


@agent_bp.get(AGENT)
@document_response(Envelope[AgentDetail], 200)
async def get_agent(agent_id: str) -> Response:
    return await _call(canvas_service.get_agent, agent_id)


@agent_bp.put(AGENT)
@validate_request(UpdateAgentBody)
@document_response(Envelope[AgentDetail], 200)
async def save_agent(agent_id: str, data: UpdateAgentBody) -> Response:
    changes = data.model_dump(exclude={"revision"}, exclude_unset=True)
    if None in changes.values():
        return service_error_response(ServiceError(Kind.INVALID, "fields_invalid", "agent updates require concrete values"))
    return await _call(canvas_service.save_agent, agent_id, data.revision, changes)


@agent_bp.delete(AGENT)
@document_response(Envelope[DeletedCanvas], 200)
async def delete_agent(agent_id: str) -> Response:
    return await _call(canvas_service.delete_agent, agent_id)


@agent_bp.post(SESSIONS)
@validate_request(SessionInput)
@document_response(Envelope[SessionDetail], 200)
async def create_session(agent_id: str, data: SessionInput) -> Response:
    return await _call(agent_session_service.create_session, agent_id, data.name)


@agent_bp.get(SESSIONS)
@document_response(Envelope[Page[SessionDetail]], 200)
async def list_sessions(agent_id: str) -> Response:
    try:
        return await _call(agent_session_service.list_sessions, agent_id, *_page())
    except ServiceError as exc:
        return service_error_response(exc)


@agent_bp.delete(SESSION)
@document_response(Envelope[DeletedSessions], 200)
async def delete_session(agent_id: str, session_id: str) -> Response:
    return await _call(agent_session_service.delete_sessions, agent_id, [session_id])


@agent_bp.delete(SESSIONS)
@validate_request(BulkDeleteSessions)
@document_response(Envelope[DeletedSessions], 200)
async def bulk_delete_sessions(agent_id: str, data: BulkDeleteSessions) -> Response:
    return await _call(agent_session_service.delete_sessions, agent_id, data.ids)
