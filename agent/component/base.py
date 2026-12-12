"""The capability interface for workflow node implementations."""
from collections.abc import Callable
from typing import Protocol

from agent.dsl import ComponentSpec, Json
from agent.state import RunState


class Component(Protocol):
    async def run(self, params: dict[str, Json], state: RunState) -> dict[str, Json]:
        """Execute one node and return its declared outputs."""
        ...


type ComponentFactory = Callable[[ComponentSpec], Component]
