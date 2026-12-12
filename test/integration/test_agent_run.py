"""Workflow entry routes with real session storage, locks and provider fixtures."""
# ruff: noqa: F401, F811 -- imported fixtures are discovered and shadowed by pytest.
import asyncio
import json
from contextlib import aclosing
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from agent.component import llm
from agent.tools import retrieval
from api.apps import create_app
from api.db.database import DB
from api.db.models import API4Conversation
from api.db.services import agent_run_service
from api.db.services.auth_service import AUTH_JWT, Principal
from common.settings import RedisSettings
from test.conftest import stack_env
from test.helpers.app import StubPrincipalResolver, memory_settings
from test.integration.test_agent_resources import AGENTS, create, workspace

pytestmark = pytest.mark.integration
COMPLETIONS = "/api/v1/agents/chat/completions"
_REAL_SEARCH = retrieval.retrieval_service.search
FIXTURE = Path(__file__).parents[1] / "fixtures" / "agent" / "dsl" / "four_nodes.json"
CHUNK = {
    "chunk_id": "chunk-1", "doc_id": "document-1", "doc_name": "Field guide", "dataset_id": "dataset-1",
    "content": "The river marker is blue.", "similarity": 0.99, "term_similarity": 0.90, "vector_similarity": 0.80,
}


@pytest.fixture
def configured(workspace, monkeypatch):
    owner, _, _, tenant = workspace
    principal = Principal(owner, tenant, "owner", AUTH_JWT, False)
    env = stack_env()
    settings = memory_settings(redis=RedisSettings("127.0.0.1", int(env.get("REDIS_PORT", "6380")), env.get("REDIS_PASSWORD", ""), 0))
    resolver = StubPrincipalResolver(principal=principal)
    http = create_app(settings, principal_resolver=resolver).test_client()
    headers = {"Authorization": f"Bearer {resolver.token}"}

    def search(scoped_principal, scoped_workspace, params, _settings):
        assert scoped_principal == principal and scoped_workspace.tenant_id == tenant
        assert params["question"] == "Which color is the river marker?"
        return {"chunks": [CHUNK], "total": 1}

    class ModelFixture:
        provider = "OpenAI"
        model = "gpt-4o-mini"
        context_tokens = 8192

        async def async_chat_streamly(self, system, history, config):
            assert CHUNK["content"] in system
            assert history[-1]["content"] == "Which color is the river marker?"
            yield "The river marker "
            yield "is blue.##0$$"

    monkeypatch.setattr(retrieval.retrieval_service, "search", search)
    monkeypatch.setattr(llm, "_get_bundle", lambda *args: ModelFixture())
    return SimpleNamespace(http=http, headers=headers, principal=principal, settings=settings)


async def test_stream_and_sync_use_same_graph_and_version(configured):
    agent = await create(configured.http, configured.headers, "River survey", dsl=json.loads(FIXTURE.read_text()))
    body = {"agent_id": agent["id"], "message": "Which color is the river marker?"}
    response = await configured.http.post(COMPLETIONS, headers=configured.headers, json={**body, "stream": True})
    assert response.status_code == 200
    assert response.headers["X-Accel-Buffering"] == "no"
    text = (await response.get_data()).decode()
    lines = [line[6:] for line in text.splitlines() if line.startswith("data: ")]
    assert lines[-1] == "[DONE]"
    events = [json.loads(line)["data"] for line in lines[:-1]]
    assert [event["data"]["sequence"] for event in events] == list(range(1, len(events) + 1))
    assert events[0]["type"] == "workflow_started" and events[-1]["type"] == "workflow_finished"
    assert [e["data"]["component_id"] for e in events if e["type"] == "node_started"] == ["begin", "retrieval_0", "generate_0", "message_0"]
    assert len([e for e in events if e["type"] == "node_finished"]) == 4
    assert "".join(e["data"]["answer"] for e in events if e["type"] == "message" and e["data"].get("delta")) == "The river marker is blue.##0$$"
    final = events[-1]
    assert final["data"]["reference"]["chunks"][0] == {"index": 0, **CHUNK}
    assert final["data"]["version_id"] == agent["version_id"]
    assert len({e["message_id"] for e in events}) == len({e["session_id"] for e in events}) == 1
    body["session_id"] = final["session_id"]
    sync = await configured.http.post(COMPLETIONS, headers=configured.headers, json={**body, "stream": False})
    assert sync.status_code == 200, await sync.get_json()
    assert (await sync.get_json())["data"]["data"]["answer"] == final["data"]["answer"]
    with DB.connection_context():
        assert API4Conversation.get_by_id(final["session_id"]).round == 2


async def test_cancelling_stream_releases_real_session_lease(configured, monkeypatch):
    agent = await create(configured.http, configured.headers, "River survey", dsl=json.loads(FIXTURE.read_text()))

    class BlockingModel:
        provider = "OpenAI"
        model = "gpt-4o-mini"
        context_tokens = 8192

        async def async_chat_streamly(self, system, history, config):
            yield "waiting"
            await asyncio.Event().wait()

    monkeypatch.setattr(llm, "_get_bundle", lambda *args: BlockingModel())
    turn = agent_run_service.prepare(configured.settings, configured.principal, agent["id"], "Which color is the river marker?", None)
    async with aclosing(agent_run_service.events(turn)) as source:
        async for event in source:
            if event["type"] == "message":
                break
    lease = agent_run_service.conversation_service.acquire_turn(configured.settings, turn.session_id)
    assert lease.release()
    with DB.connection_context():
        assert API4Conversation.get_by_id(turn.session_id).round == 0


async def test_retrieval_refuses_unowned_dataset_before_provider(configured, monkeypatch):
    from api.db.models import Knowledgebase

    foreign = uuid4().hex
    with DB.connection_context():
        Knowledgebase.create(id=foreign, tenant_id=uuid4().hex, name="Private source", embd_id="unused", created_by=uuid4().hex)
    definition = json.loads(FIXTURE.read_text())
    definition["components"]["retrieval_0"]["obj"]["params"]["dataset_ids"] = [foreign]
    agent = await create(configured.http, configured.headers, "Private dataset binding", dsl=definition)
    monkeypatch.setattr(retrieval.retrieval_service, "search", _REAL_SEARCH)

    def forbidden_call(*_args):
        pytest.fail("unauthorized retrieval must not reach the model")

    monkeypatch.setattr(llm, "_get_bundle", forbidden_call)
    failed = await configured.http.post(
        COMPLETIONS, headers=configured.headers,
        json={"agent_id": agent["id"], "message": "Read this dataset", "stream": False},
    )
    assert failed.status_code == 404
