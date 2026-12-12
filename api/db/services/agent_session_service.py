"""Per-user sessions pinned to a scoped agent version."""
from __future__ import annotations

from typing import Any
from uuid import uuid4

from api.db.database import DB, transaction
from api.db.models import API4Conversation
from api.db.services.auth_service import Principal
from api.db.services.canvas_replica_service import load_version
from api.db.services.canvas_service import agent_not_found, load_agent
from api.db.services.dialog_rules import is_id
from api.db.services.service_errors import Kind, ServiceError

_SOURCE = "agent"


def _scope(agent_id: str, user_id: str) -> Any:
    return (API4Conversation.dialog_id == agent_id) & (API4Conversation.user_id == user_id) & (API4Conversation.source == _SOURCE)


def _view(row: API4Conversation) -> dict[str, Any]:
    return {
        "id": row.id, "agent_id": row.dialog_id, "name": row.name or "",
        "version_id": row.dsl.get("version_id") if isinstance(row.dsl, dict) else None,
        "update_time": int(row.update_time or 0),
    }


def create_session(principal: Principal, agent_id: str, name: str) -> dict[str, Any]:
    with DB.connection_context(), transaction():
        agent = load_agent(principal, agent_id, locked=True)
        version = load_version(agent)
        return _view(API4Conversation.create(
            id=uuid4().hex, dialog_id=agent.id, user_id=principal.user_id, name=name.strip() or "New run",
            source=_SOURCE, message=[], dsl={"version_id": version.id}, version_title=version.title,
        ))


def list_sessions(principal: Principal, agent_id: str, page: int, page_size: int) -> dict[str, Any]:
    with DB.connection_context():
        load_agent(principal, agent_id)
        query = API4Conversation.select(
            API4Conversation.id, API4Conversation.dialog_id, API4Conversation.name, API4Conversation.dsl, API4Conversation.update_time,
        ).where(_scope(agent_id, principal.user_id))
        rows = query.order_by(API4Conversation.update_time.desc(), API4Conversation.id).paginate(page, page_size)
        return {"items": [_view(row) for row in rows], "total": query.count()}


def delete_sessions(principal: Principal, agent_id: str, ids: list[str]) -> dict[str, int]:
    if not ids or len(ids) > 100 or len(ids) != len(set(ids)):
        raise ServiceError(Kind.INVALID, "fields_invalid", "provide 1 to 100 distinct session ids")
    if not all(is_id(session_id) for session_id in ids):
        raise agent_not_found()
    with DB.connection_context(), transaction():
        load_agent(principal, agent_id, locked=True)
        scope = _scope(agent_id, principal.user_id) & API4Conversation.id.in_(ids)
        deleted = API4Conversation.delete().where(scope).execute()
        if deleted != len(ids):
            raise agent_not_found()
        return {"deleted": deleted}
