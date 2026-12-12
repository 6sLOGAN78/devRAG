"""Prepare a visible workflow reply and preserve its generated references."""
import re

from agent.dsl import Json
from agent.state import RunState, WorkflowError

_GENERATE_OUTPUT = re.compile(r"\{([A-Za-z0-9_.-]+)\.content\}")


def generation_source(template: object) -> str | None:
    match = _GENERATE_OUTPUT.fullmatch(template) if isinstance(template, str) else None
    return match[1] if match else None


class Message:
    def __init__(self, source_id: str | None):
        self.source_id = source_id

    async def run(self, params: dict[str, Json], state: RunState) -> dict[str, Json]:
        text = params.get("text")
        if not isinstance(text, str):
            raise WorkflowError("invalid_node_input", "Message requires text")
        reference = {"chunks": [], "doc_aggs": []}
        if self.source_id is not None:
            candidate = state.output(self.source_id).get("reference")
            if isinstance(candidate, dict):
                reference = candidate
        return {"answer": text, "reference": reference}
