"""Runtime state scoped to a single graph invocation."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from types import MappingProxyType
from uuid import uuid4

from agent.dsl import Json


class WorkflowError(ValueError):
    def __init__(self, reason: str, message: str, *, component_id: str | None = None):
        self.reason = reason
        self.component_id = component_id
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class RunInputs:
    """Values supplied by the caller after its workspace and file checks."""

    query: str
    user_id: str
    conversation_turns: int = 0
    files: tuple[dict[str, Json], ...] = ()
    values: Mapping[str, Json] = field(default_factory=dict)


class RunState:
    version = 1

    def __init__(self, inputs: RunInputs):
        self.run_id = uuid4().hex
        self._system: dict[str, Json] = {
            "query": inputs.query,
            "user_id": inputs.user_id,
            "conversation_turns": inputs.conversation_turns,
            "files": [deepcopy(item) for item in inputs.files],
        }
        self._inputs = deepcopy(dict(inputs.values))
        self._outputs: dict[str, dict[str, Json]] = {}
        self._invocations: dict[str, str] = {}

    @property
    def path(self) -> tuple[str, ...]:
        return tuple(self._outputs)

    @property
    def invocations(self) -> Mapping[str, str]:
        return MappingProxyType(self._invocations)

    def system(self, field_name: str) -> Json:
        return deepcopy(self._system[field_name])

    def inputs(self) -> dict[str, Json]:
        return deepcopy(self._inputs)

    def output(self, component_id: str) -> dict[str, Json]:
        return deepcopy(self._outputs[component_id])

    def value(self, component_id: str, field_name: str) -> Json:
        if component_id == "sys":
            return self.system(field_name)
        return deepcopy(self._outputs[component_id][field_name])

    def record(self, component_id: str, output: dict[str, Json]) -> None:
        if component_id in self._outputs:
            raise WorkflowError("duplicate_invocation", "component output was already recorded", component_id=component_id)
        self._invocations[component_id] = f"{self.run_id}:{len(self._outputs) + 1}"
        self._outputs[component_id] = deepcopy(output)
