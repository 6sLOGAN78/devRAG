"""Agent resource HTTP, migration and persistence contracts against MySQL."""

from uuid import uuid4

import pytest

from api.apps import create_app
from api.db.database import DB, init_database
from api.db.migrations.runner import run_migrations
from api.db.models import API4Conversation, UserCanvas, UserCanvasVersion, UserTenant
from api.db.services.auth_service import AUTH_JWT, Principal
from test.helpers.app import StubPrincipalResolver, memory_settings
from test.helpers.db import app_connection_settings, scratch_database

pytestmark = pytest.mark.integration
AGENTS = "/api/v1/agents"


@pytest.fixture
def workspace():
    with scratch_database() as name:
        database = init_database(app_connection_settings(name))
        run_migrations(database)
        owner, teammate, outsider, tenant = (uuid4().hex for _ in range(4))
        try:
            with DB.connection_context():
                UserTenant.create(id=uuid4().hex, tenant_id=tenant, user_id=teammate, role="normal", invited_by=owner)
            yield owner, teammate, outsider, tenant
        finally:
            database.close_all()


def client(actor, tenant):
    resolver = StubPrincipalResolver(principal=Principal(actor, tenant, "owner", AUTH_JWT, False))
    return create_app(memory_settings(), principal_resolver=resolver).test_client(), {"Authorization": f"Bearer {resolver.token}"}


async def create(http, headers, title, **extra):
    response = await http.post(AGENTS, headers=headers, json={"title": title, **extra})
    assert response.status_code == 200, await response.get_json()
    return (await response.get_json())["data"]


async def test_crud_filters_workspace_and_rejects_stale_updates(workspace):
    owner, _, outsider, tenant = workspace
    http, headers = client(owner, tenant)
    other, other_headers = client(outsider, outsider)
    first = await create(http, headers, "First river survey")
    second = await create(http, headers, "Second bridge survey")
    response = await http.get(AGENTS + "?keywords=bridge&page=1&page_size=1", headers=headers)
    data = (await response.get_json())["data"]
    assert data["total"] == 1 and data["items"][0]["id"] == second["id"]
    path = f"{AGENTS}/{first['id']}"
    foreign = await other.get(path, headers=other_headers)
    missing = await other.get(f"{AGENTS}/{uuid4().hex}", headers=other_headers)
    assert foreign.status_code == missing.status_code == 404
    assert await foreign.get_json() == await missing.get_json()
    updated = await http.put(path, headers=headers, json={"title": "Updated", "revision": first["revision"]})
    assert updated.status_code == 200, await updated.get_json()
    current = (await updated.get_json())["data"]
    assert current["revision"] == 2 and current["version_id"] != first["version_id"]
    stale = await http.put(path, headers=headers, json={"title": "Stale", "revision": first["revision"]})
    assert stale.status_code == 409
    read = await http.get(path, headers=headers)
    assert (await read.get_json())["data"]["title"] == "Updated"
    with DB.connection_context():
        versions = list(UserCanvasVersion.select().where(UserCanvasVersion.user_canvas_id == first["id"]))
        assert {version.title for version in versions} == {"First river survey", "Updated"}
    assert (await http.delete(path, headers=headers)).status_code == 200
    assert (await http.get(path, headers=headers)).status_code == 404


async def test_scoped_team_sessions_and_all_or_nothing_bulk(workspace):
    owner, teammate, _, tenant = workspace
    http, headers = client(owner, tenant)
    member, member_headers = client(teammate, teammate)
    team = await create(http, headers, "Team notes", permission="team")
    private = await create(http, headers, "Private notes")
    team_path = f"{AGENTS}/{team['id']}"
    assert (await member.get(team_path, headers=member_headers)).status_code == 200
    assert (await member.get(f"{AGENTS}/{private['id']}", headers=member_headers)).status_code == 404
    assert (await member.put(team_path, headers=member_headers, json={"revision": 1, "title": "Foreign edit"})).status_code == 404
    path = team_path + "/sessions"
    own = await http.post(path, headers=headers, json={"name": "Owner session"})
    theirs = await member.post(path, headers=member_headers, json={"name": "Member session"})
    assert own.status_code == theirs.status_code == 200
    own, theirs = [(await res.get_json())["data"] for res in (own, theirs)]
    assert own["version_id"] == team["version_id"] == theirs["version_id"]
    await http.put(team_path, headers=headers, json={"revision": 1, "title": "New team name"})
    with DB.connection_context():
        row = API4Conversation.get_by_id(own["id"])
        assert row.source == "agent" and row.dsl["version_id"] == team["version_id"]
    rejected = await http.delete(path, headers=headers, json={"ids": [own["id"], theirs["id"]]})
    assert rejected.status_code == 404
    listing = await http.get(path, headers=headers)
    assert [row["id"] for row in (await listing.get_json())["data"]["items"]] == [own["id"]]
    assert (await http.delete(f"{path}/{theirs['id']}", headers=headers)).status_code == 404
    assert (await http.delete(path, headers=headers, json={"ids": [own["id"]]})).status_code == 200


async def test_invalid_definition_creates_no_agent(workspace):
    owner, _, _, tenant = workspace
    http, headers = client(owner, tenant)
    invalid = {"components": {"begin": {"obj": {"component_name": "UnavailableClass"}, "downstream": [], "upstream": []}}}
    response = await http.post(AGENTS, headers=headers, json={"title": "Invalid", "dsl": invalid})
    assert response.status_code == 400
    with DB.connection_context():
        assert not UserCanvas.select().exists()
        assert not UserCanvasVersion.select().exists()


async def test_upgrade_keeps_legacy_canvas_unassigned(workspace):
    from importlib import import_module

    owner, _, _, tenant = workspace
    legacy_id = uuid4().hex
    with DB.connection_context():
        UserCanvas.create(id=legacy_id, user_id=owner, title="Legacy canvas")
        DB.execute_sql("ALTER TABLE user_canvas DROP COLUMN tenant_id, DROP COLUMN version_id, DROP COLUMN revision, DROP COLUMN status")
        migration = import_module("api.db.migrations.0008_agent_workspaces")
        migration.upgrade(DB)
        migration.upgrade(DB)
        legacy = UserCanvas.get_by_id(legacy_id)
        assert legacy.title == "Legacy canvas" and legacy.tenant_id is None
        assert legacy.version_id is None and legacy.revision == 1 and legacy.status == "1"
    http, headers = client(owner, tenant)
    assert (await http.get(f"{AGENTS}/{legacy_id}", headers=headers)).status_code == 404
    assert (await create(http, headers, "After migration"))["version_id"]


async def test_version_lookup_binds_to_parent(workspace):
    from api.db.services.canvas_replica_service import load_version
    from api.db.services.service_errors import Kind, ServiceError

    owner, _, _, tenant = workspace
    http, headers = client(owner, tenant)
    first = await create(http, headers, "One parent")
    other = await create(http, headers, "Another parent")
    with DB.connection_context():
        parent = UserCanvas.get_by_id(first["id"])
        assert load_version(parent).id == first["version_id"]
        with pytest.raises(ServiceError) as err:
            load_version(parent, other["version_id"])
        assert err.value.kind == Kind.NOT_FOUND
