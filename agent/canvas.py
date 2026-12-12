"""Serial execution of the reachable part of a validated workflow."""
from collections.abc import Mapping

from agent.component.base import ComponentFactory
from agent.component.begin import Begin
from agent.dsl import CanvasDSL
from agent.registry import NodeKind
from agent.state import RunInputs, RunState, WorkflowError
from agent.variables import resolve


class Graph:
    def __init__(self, definition: CanvasDSL, *, factories: Mapping[NodeKind, ComponentFactory] | None = None):
        self.definition = definition
        self._factories = dict(factories or {})
        reachable = {definition.entry_id}
        order: list[str] = []
        for component_id in definition.order:
            if component_id not in reachable:
                continue
            spec = definition.components[component_id]
            if component_id == "sys":
                raise WorkflowError("reserved_component_id", "sys is reserved for workflow inputs", component_id=component_id)
            if spec.kind != NodeKind.BEGIN and spec.kind not in self._factories:
                raise WorkflowError("component_unavailable", f"{spec.kind} is unavailable", component_id=component_id)
            order.append(component_id)
            reachable.update(spec.downstream)
        self._order = tuple(order)

    async def run(self, inputs: RunInputs) -> RunState:
        state = RunState(inputs)
        for component_id in self._order:
            spec = self.definition.components[component_id]
            try:
                params = {key: resolve(value, state) for key, value in spec.params.items()}
                component = Begin() if spec.kind == NodeKind.BEGIN else self._factories[spec.kind](spec)
                state.record(component_id, await component.run(params, state))
            except WorkflowError as exc:
                if exc.component_id is not None:
                    raise
                raise WorkflowError(exc.reason, str(exc), component_id=component_id) from exc
        return state
