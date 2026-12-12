"""Workflow SSE and scoped citations at the deployed ingress."""
# ruff: noqa: F401, F811 -- pytest discovers imported fixtures and parameters shadow their names.
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from test.helpers.fake_provider import FakeProvider
from test.helpers.planted import FACTS
from test.testcases.test_chat_assistant_flow import MODEL
from test.testcases.test_chat_flow import fake, registry, world  # noqa: F401
from test.testcases.test_provider_flow import api, ok
from test.testcases.test_retrieval_flow import search

pytestmark = pytest.mark.e2e
AGENTS = "/api/v1/agents"
COMPLETIONS = AGENTS + "/chat/completions"
WORKFLOW = Path(__file__).parents[1] / "fixtures" / "agent" / "dsl" / "four_nodes.json"


def test_workflow_sse_and_sync_share_scoped_citations(ingress: httpx.Client, world: SimpleNamespace, fake: FakeProvider) -> None:
    fake.reset()
    dsl = json.loads(WORKFLOW.read_text())
    dsl["components"]["retrieval_0"]["obj"]["params"].update({
        "dataset_ids": [world.planted.dataset_id], "vector_similarity_weight": 0, "similarity_threshold": 0, "size": 4,
    })
    dsl["components"]["generate_0"]["obj"]["params"]["model_id"] = MODEL
    owner = world.owner
    agent = ok(api(ingress, "POST", AGENTS, owner.token, body={"title": "Cited workflow smoke fixture", "dsl": dsl}))
    try:
        body = {"agent_id": agent["id"], "message": FACTS[0].question}
        streamed = api(ingress, "POST", COMPLETIONS, owner.token, body={**body, "stream": True})
        assert streamed.status_code == 200
        assert streamed.headers["content-type"].startswith("text/event-stream")
        assert streamed.headers["x-accel-buffering"] == "no"
        frames = [line[6:] for line in streamed.text.splitlines() if line.startswith("data: ")]
        assert frames[-1] == "[DONE]"
        events = [json.loads(frame)["data"] for frame in frames[:-1]]
        assert events[0]["type"] == "workflow_started" and events[-1]["type"] == "workflow_finished"
        assert len({event["message_id"] for event in events}) == len({event["session_id"] for event in events}) == 1
        expected_order = ["begin", "retrieval_0", "generate_0", "message_0"]
        assert [e["data"]["component_id"] for e in events if e["type"] == "node_started"] == expected_order
        assert [e["data"]["component_id"] for e in events if e["type"] == "node_finished"] == expected_order
        assert any(e["type"] == "message" and e["data"].get("delta") for e in events)
        final = events[-1]["data"]
        matching = ok(search(ingress, owner, [world.planted.dataset_id], body["message"], vector_similarity_weight=0, similarity_threshold=0))
        assert final["status"] == "complete" and "##0$$" in final["answer"]
        assert final["reference"]["chunks"][0]["chunk_id"] == matching["chunks"][0]["chunk_id"]
        assert FACTS[0].token in final["reference"]["chunks"][0]["content"]
        assert all(row["dataset_id"] == world.planted.dataset_id for row in final["reference"]["chunks"])
        synced = ok(api(ingress, "POST", COMPLETIONS, owner.token, body={
            **body, "stream": False, "session_id": events[-1]["session_id"],
        }))
        assert synced["data"]["reference"] == final["reference"]
        assert synced["data"]["version_id"] == agent["version_id"]
        assert len(fake.chat_requests()) == 2
    finally:
        api(ingress, "DELETE", f"{AGENTS}/{agent['id']}", owner.token)
