"""Workspace-scoped agent drafts."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from agent.dsl import DSLError, Json, load_dsl
from api.db.database import DB, transaction
from api.db.models import UserCanvas
from api.db.services.auth_service import Principal
from api.db.services.canvas_replica_service import record_version
from api.db.services.dialog_rules import is_id
from api.db.services.service_errors import Kind, ServiceError
from api.db.services.tenant_scope import PERMISSION_ME, PERMISSION_TEAM, resolve_scope, scope_for_tenant

_LIVE = "1"
_KIND = "agent_canvas"
_MEMBER_ROLES = {"owner", "admin", "normal"}
_EMPTY_DSL = {"components": {"begin": {"obj": {"component_name": "Begin"}, "upstream": [], "downstream": []}}}


@dataclass(frozen=True)
class AgentDraft:
    title: str
    description: str
    permission: str
    dsl: str | dict[str, Json] | None


def agent_not_found() -> ServiceError:
    return ServiceError(Kind.NOT_FOUND, "agent_not_found", "not found")


def _validate(draft: AgentDraft) -> dict[str, Any]:
    title = draft.title.strip()
    if not title or len(title) > 255 or len(draft.description) > 4000 or draft.permission not in (PERMISSION_ME, PERMISSION_TEAM):
        raise ServiceError(Kind.INVALID, "fields_invalid", "invalid agent title, description or permission")
    try:
        dsl = load_dsl(_EMPTY_DSL if draft.dsl is None else draft.dsl).to_dict()
    except DSLError as exc:
        raise ServiceError(Kind.INVALID, exc.reason, "invalid workflow definition", data={"field": exc.path}) from exc
    return {"title": title, "description": draft.description, "permission": draft.permission, "dsl": dsl}


def _visible() -> Any:
    return (UserCanvas.status == _LIVE) & (UserCanvas.canvas_category == _KIND)


def load_agent(principal: Principal, agent_id: str, *, write: bool = False, locked: bool = False) -> UserCanvas:
    if not is_id(agent_id):
        raise agent_not_found()
    query = UserCanvas.select().where((UserCanvas.id == agent_id) & _visible() & UserCanvas.tenant_id.is_null(False))
    agent = (query.for_update() if locked else query).first()
    if agent is None:
        raise agent_not_found()
    scope = scope_for_tenant(principal, agent.tenant_id)
    is_owner = agent.user_id == principal.user_id
    if scope is None or scope.role not in _MEMBER_ROLES or (not is_owner and (write or agent.permission != PERMISSION_TEAM)):
        raise agent_not_found()
    return agent


def _view(row: UserCanvas, *, detail: bool = False) -> dict[str, Any]:
    result = {
        "id": row.id, "tenant_id": row.tenant_id, "title": row.title or "", "description": row.description or "",
        "permission": row.permission, "revision": row.revision, "version_id": row.version_id,
        "update_time": int(row.update_time or 0),
    }
    if detail:
        result["dsl"] = row.dsl
    return result


def create_agent(principal: Principal, tenant_id: str | None, draft: AgentDraft) -> dict[str, Any]:
    values = _validate(draft)
    with DB.connection_context(), transaction():
        scope = resolve_scope(principal, tenant_id)
        if scope is None or scope.role not in _MEMBER_ROLES:
            raise agent_not_found()
        agent = UserCanvas.create(id=uuid4().hex, tenant_id=scope.tenant_id, user_id=principal.user_id, **values)
        agent.version_id = record_version(agent).id
        agent.save()
        return _view(agent, detail=True)


def list_agents(principal: Principal, tenant_id: str | None, keywords: str, page: int, page_size: int) -> dict[str, Any]:
    with DB.connection_context():
        scope = resolve_scope(principal, tenant_id)
        if scope is None or scope.role not in _MEMBER_ROLES:
            raise agent_not_found()
        where = _visible() & (UserCanvas.tenant_id == scope.tenant_id) & (
            (UserCanvas.user_id == principal.user_id) | (UserCanvas.permission == PERMISSION_TEAM)
        )
        if keywords:
            where &= UserCanvas.title.contains(keywords) | UserCanvas.description.contains(keywords)
        query = UserCanvas.select(
            UserCanvas.id, UserCanvas.tenant_id, UserCanvas.title, UserCanvas.description,
            UserCanvas.permission, UserCanvas.revision, UserCanvas.version_id, UserCanvas.update_time,
        ).where(where)
        rows = query.order_by(UserCanvas.update_time.desc(), UserCanvas.id).paginate(page, page_size)
        return {"items": [_view(row) for row in rows], "total": query.count()}


def get_agent(principal: Principal, agent_id: str) -> dict[str, Any]:
    with DB.connection_context():
        return _view(load_agent(principal, agent_id), detail=True)


def save_agent(principal: Principal, agent_id: str, revision: int, changes: dict[str, Any]) -> dict[str, Any]:
    with DB.connection_context(), transaction():
        agent = load_agent(principal, agent_id, write=True, locked=True)
        if agent.revision != revision:
            raise ServiceError(Kind.CONFLICT, "agent_revision_conflict", "workflow changed. Reload before saving again.")
        if not changes:
            raise ServiceError(Kind.INVALID, "fields_invalid", "provide at least one field to save")
        updated = AgentDraft(
            changes.get("title", agent.title),
            changes.get("description", agent.description),
            changes.get("permission", agent.permission),
            changes.get("dsl", agent.dsl),
        )
        for name, value in _validate(updated).items():
            setattr(agent, name, value)
        agent.revision += 1
        agent.version_id = record_version(agent).id
        agent.save()
        return _view(agent, detail=True)


def delete_agent(principal: Principal, agent_id: str) -> dict[str, str]:
    with DB.connection_context(), transaction():
        agent = load_agent(principal, agent_id, write=True, locked=True)
        agent.status = "0"
        agent.save()
        return {"deleted": agent_id}
