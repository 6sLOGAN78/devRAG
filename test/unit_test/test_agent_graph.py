"""Behavior of the headless, serial workflow runner."""
import importlib.util
import json
from pathlib import Path

import pytest

from agent.dsl import load_dsl
from agent.registry import NodeKind

pytestmark = pytest.mark.unit
FIXTURE = Path(__file__).parents[1] / "fixtures" / "agent" / "dsl" / "four_nodes.json"


def make_graph(**options):
    assert importlib.util.find_spec("agent.canvas"), "Saved graphs need a headless execution entry point"
    from agent.canvas import Graph

    definition = json.loads(FIXTURE.read_text())
    definition["globals"]["sys.user_id"] = "saved-draft-user"
    definition["globals"]["sys.files"] = [{"id": "saved-draft-file"}]
    definition["components"]["retrieval_0"]["obj"]["params"]["requester"] = "{sys.user_id}"
    definition["components"]["retrieval_0"]["obj"]["params"]["files"] = "{sys.files}"
    definition["components"]["retrieval_0"]["obj"]["params"]["turns"] = "{sys.conversation_turns}"
    definition["components"]["generate_0"]["obj"]["params"]["unused"] = "{retrieval_0.none}"
    definition["components"]["message_0"]["obj"]["params"]["text"] = "Answer: {generate_0.content}"
    return Graph(load_dsl(definition), **options)


class Retrieval:
    async def run(self, params, state):
        return {"chunks": [{"text": params["query"]}], "none": None, "request": params}


class Generate:
    async def run(self, params, state):
        assert isinstance(params["context"], list)
        if "unused" in params:
            assert params["unused"] is None
        return {"content": params["context"][0]["text"]}


class Message:
    async def run(self, params, state):
        return {"answer": params["text"]}


def factories():
    return {
        NodeKind.RETRIEVAL: lambda spec: Retrieval(),
        NodeKind.LLM: lambda spec: Generate(),
        NodeKind.MESSAGE: lambda spec: Message(),
    }


async def test_runs_from_begin_and_preserves_typed_refs():
    graph = make_graph(factories=factories())
    from agent.state import RunInputs

    state = await graph.run(RunInputs("The river marker is blue.", "member-a", 3, ({"id": "owned-file"},)))
    assert state.path == ("begin", "retrieval_0", "generate_0", "message_0")
    assert state.output("message_0") == {"answer": "Answer: The river marker is blue."}
    assert state.output("retrieval_0")["request"] == {
        "query": "The river marker is blue.", "requester": "member-a", "files": [{"id": "owned-file"}], "turns": 3,
    }


async def test_repeated_runs_have_distinct_state_and_invocations():
    from agent.canvas import Graph
    from agent.state import RunInputs

    graph = Graph(load_dsl(json.loads(FIXTURE.read_text())), factories=factories())
    a = await graph.run(RunInputs("first", "member-a"))
    b = await graph.run(RunInputs("second", "member-b"))
    quote = a.output("retrieval_0")
    quote["chunks"][0]["text"] = "changed"
    assert a.output("retrieval_0")["chunks"] == [{"text": "first"}]
    assert b.output("retrieval_0")["chunks"] == [{"text": "second"}]
    assert a.invocations["begin"] != b.invocations["begin"]
    assert a.version == b.version == 1


def test_unavailable_nodes_fail_before_any_factory_runs():
    from agent.state import WorkflowError

    calls = []

    def retrieval(spec):
        calls.append(spec)
        return Retrieval()

    with pytest.raises(WorkflowError) as err:
        make_graph(factories={NodeKind.RETRIEVAL: retrieval})
    assert err.value.reason == "component_unavailable"
    assert err.value.component_id == "generate_0"
    assert calls == []


async def test_missing_references_fail_without_silently_interpolating():
    from agent.canvas import Graph
    from agent.state import RunInputs, WorkflowError

    data = json.loads(FIXTURE.read_text())
    data["components"]["message_0"]["obj"]["params"]["text"] = "{generate_0.absent}"
    graph = Graph(load_dsl(data), factories=factories())
    with pytest.raises(WorkflowError) as err:
        await graph.run(RunInputs("blue", "member"))
    assert err.value.reason == "unresolved_variable"
    assert err.value.component_id == "message_0"


async def test_begin_checks_declared_inputs_and_copies_defaults():
    from agent.canvas import Graph
    from agent.state import RunInputs, WorkflowError

    definition = load_dsl({"components": {"begin": {
        "obj": {"component_name": "Begin", "params": {"inputs": [
            {"name": "title", "type": "string", "required": True},
            {"name": "count", "type": "integer", "default": 2},
        ]}}, "upstream": [], "downstream": [],
    }}})
    graph = Graph(definition)
    with pytest.raises(WorkflowError) as err:
        await graph.run(RunInputs("query", "member"))
    assert err.value.reason == "invalid_input"
    state = await graph.run(RunInputs("query", "member", values={"title": "Test"}))
    assert state.output("begin") == {"query": "query", "files": [], "title": "Test", "count": 2}
    with pytest.raises(WorkflowError) as err:
        await graph.run(RunInputs("query", "member", values={"title": "Test", "count": True}))
    assert err.value.reason == "invalid_input"
