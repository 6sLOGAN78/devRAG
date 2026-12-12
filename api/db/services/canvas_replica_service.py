"""Append-only workflow snapshots owned by a single canvas."""
from __future__ import annotations

from uuid import uuid4

from api.db.models import UserCanvas, UserCanvasVersion
from api.db.services.service_errors import Kind, ServiceError


def record_version(canvas: UserCanvas) -> UserCanvasVersion:
    """Create a version within the caller's canvas transaction."""
    return UserCanvasVersion.create(
        id=uuid4().hex,
        user_canvas_id=canvas.id,
        dsl=canvas.dsl,
        title=canvas.title,
        description=canvas.description,
        release=canvas.release,
    )


def load_version(canvas: UserCanvas, version_id: str | None = None) -> UserCanvasVersion:
    """Read a snapshot after the caller has authorized the parent canvas."""
    version = UserCanvasVersion.get_or_none(
        (UserCanvasVersion.id == (version_id if version_id is not None else canvas.version_id)) &
        (UserCanvasVersion.user_canvas_id == canvas.id)
    )
    if version is None:
        raise ServiceError(Kind.NOT_FOUND, "agent_not_found", "not found")
    return version
