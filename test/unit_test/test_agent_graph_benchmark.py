"""Report headless state execution samples with exact work assertions."""
from statistics import median
from time import perf_counter

import pytest

from agent.dsl import load_dsl
from agent.registry import NodeKind

pytestmark = pytest.mark.unit


class Step:
    async def run(self, params, state):
        return {"count": params["count"]}


@pytest.mark.parametrize("size", [4, 64])
async def test_serial_graph_benchmark(size):
    from agent.canvas import Graph
    from agent.state import RunInputs

    ids = ["begin"] + [f"step_{i}" for i in range(1, size)]
    components = {}
    for index, node in enumerate(ids):
        components[node] = {
            "obj": {"component_name": "Message", "params": {"count": index}} if index else {"component_name": "Begin"},
            "upstream": ids[index - 1:index] if index else [],
            "downstream": ids[index + 1:index + 2],
        }
    graph = Graph(load_dsl({"components": components}), factories={NodeKind.MESSAGE: lambda spec: Step()})
    samples = []
    for _ in range(9):
        started = perf_counter()
        state = await graph.run(RunInputs("sample", "bench-user"))
        samples.append((perf_counter() - started) * 1000)
        assert state.path == tuple(ids)
        assert state.output(ids[-1]) == {"count": size - 1}
        assert len(set(state.invocations.values())) == size
    print(f"{size} nodes, {len(samples)} runs, median {median(samples):.3f} ms, max {max(samples):.3f} ms")
