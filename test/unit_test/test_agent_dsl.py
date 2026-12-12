"""Executable contracts for saved agent definitions."""
import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
FIXTURES = Path(__file__).parents[1] / "fixtures" / "agent" / "dsl"


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


@pytest.fixture
def dsl():
    assert importlib.util.find_spec("agent"), "A workflow DSL decoder is required to load the saved fixtures"
    from agent import dsl

    return dsl


def test_canonical_dsl_preserves_editor_metadata(dsl):
    original = fixture("four_nodes")
    decoded = dsl.load_dsl(original)
    assert decoded.entry_id == "begin"
    assert decoded.order == ("begin", "retrieval_0", "generate_0", "message_0")
    assert decoded.components["generate_0"].kind == "LLM"
    assert decoded.components["generate_0"].params["context"] == "{retrieval_0.chunks}"
    assert decoded.to_dict() == original
    original["layout"]["viewport"]["zoom"] = 1
    assert decoded.to_dict()["layout"]["viewport"]["zoom"] == 0.75
    exported = decoded.to_dict()
    exported["globals"]["locale"] = "en"
    assert decoded.to_json() == dsl.load_dsl(decoded.to_json()).to_json()
    assert decoded.to_dict()["globals"]["locale"] == "zh"


def test_legacy_defaults(dsl):
    result = dsl.load_dsl(fixture("legacy_begin")).to_dict()
    assert result == {
        "components": {
            "begin": {"obj": {"component_name": "Begin", "params": {}}, "upstream": [], "downstream": []},
        },
        "version": 1, "history": [], "retrieval": {}, "globals": {}, "path": [],
    }


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("upstream", ["removed"], "unknown_edge"),
        ("upstream", [], "asymmetric_edge"),
        ("upstream", ["begin", "begin"], "duplicate_edge"),
        ("downstream", ["retrieval_0"], "cycle"),
    ],
)
def test_invalid_edges(dsl, field, value, reason):
    original = fixture("four_nodes")
    original["components"]["retrieval_0"][field] = value
    with pytest.raises(dsl.DSLError) as err:
        dsl.load_dsl(original)
    assert err.value.reason == reason


def test_nested_graph_is_scoped_and_cycles_fail(dsl):
    original = fixture("nested_loop")
    decoded = dsl.load_dsl(original)
    child = decoded.components["loop_0"].subgraph
    assert child is not None and child.order == ("begin", "exit_0")
    assert dsl.load_dsl(decoded.to_json()).to_json() == decoded.to_json()
    body = original["components"]["loop_0"]["obj"]["subgraph"]["components"]
    body["exit_0"]["downstream"] = ["loop_0"]
    with pytest.raises(dsl.DSLError, match="loop_0") as wrong_scope:
        dsl.load_dsl(original)
    assert wrong_scope.value.reason == "unknown_edge"
    body["exit_0"]["downstream"] = ["begin"]
    body["begin"]["upstream"] = ["exit_0"]
    with pytest.raises(dsl.DSLError) as cycle:
        dsl.load_dsl(original)
    assert cycle.value.reason == "cycle"


def test_unknown_type_rejected_and_unavailable_type_is_data(dsl):
    original = fixture("four_nodes")
    original["components"]["generate_0"]["obj"]["component_name"] = "SpeculativePlugin"
    with pytest.raises(dsl.DSLError) as err:
        dsl.load_dsl(original)
    assert err.value.reason == "unknown_component"
    original["components"]["generate_0"]["obj"]["component_name"] = "Code"
    original["components"]["generate_0"]["obj"]["params"] = {"code": "this code is saved as text"}
    spec = dsl.load_dsl(original).components["generate_0"]
    assert spec.kind == "Code"
    assert spec.params["code"] == "this code is saved as text"


def test_disconnected_cycle_is_rejected(dsl):
    graph = fixture("legacy_begin")
    graph["components"].update({
        "a": {"obj": {"component_name": "Message"}, "upstream": ["b"], "downstream": ["b"]},
        "b": {"obj": {"component_name": "Message"}, "upstream": ["a"], "downstream": ["a"]},
    })
    with pytest.raises(dsl.DSLError) as err:
        dsl.load_dsl(graph)
    assert err.value.reason == "cycle"


@pytest.mark.parametrize("edit", ["second_begin", "exit_at_root", "unsupported_version", "bad_history", "non_container_body"])
def test_rejects_invalid_envelope_or_node_placement(dsl, edit):
    graph = fixture("legacy_begin")
    expected = {
        "second_begin": "invalid_begin", "exit_at_root": "invalid_scope", "unsupported_version": "unsupported_version",
        "bad_history": "invalid_dsl", "non_container_body": "invalid_scope",
    }[edit]
    if edit == "second_begin":
        graph["components"]["another"] = graph["components"]["begin"]
    elif edit == "exit_at_root":
        graph["components"]["exit"] = {"obj": {"component_name": "ExitLoop"}, "upstream": [], "downstream": []}
    elif edit == "unsupported_version":
        graph["version"] = 2
    elif edit == "bad_history":
        graph["history"] = {}
    else:
        graph["components"]["begin"]["obj"]["subgraph"] = fixture("legacy_begin")
    with pytest.raises(dsl.DSLError) as err:
        dsl.load_dsl(graph)
    assert err.value.reason == expected


def test_rejects_excessive_nesting_nonfinite_and_duplicate_keys(dsl):
    graph = fixture("legacy_begin")
    nested = {}
    graph["layout"] = nested
    for _ in range(100):
        nested["next"] = {}
        nested = nested["next"]
    with pytest.raises(dsl.DSLError) as deep:
        dsl.load_dsl(graph)
    assert deep.value.reason == "dsl_limit"
    with pytest.raises(dsl.DSLError) as duplicates:
        dsl.load_dsl('{"components": {}, "components": {}}')
    assert duplicates.value.reason == "invalid_dsl"
    with pytest.raises(dsl.DSLError) as nonfinite:
        dsl.load_dsl('{"layout": [1e999]}')
    assert nonfinite.value.reason == "invalid_dsl"
