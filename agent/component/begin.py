"""Workflow entry point and declared input validation."""
from typing import Any

from agent.dsl import Json
from agent.state import RunState, WorkflowError

_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list,),
}


def _input_value(field: dict[str, Any], provided: dict[str, Json]) -> tuple[str, Json]:
    name, kind, required = field.get("name"), field.get("type"), field.get("required", False)
    if not isinstance(name, str) or not name or not isinstance(kind, str) or kind not in _TYPES or type(required) is not bool:
        raise WorkflowError("invalid_input_schema", "Begin inputs require a name, type and boolean required flag")
    if name not in provided and "default" not in field and required:
        raise WorkflowError("invalid_input", f"missing required input {name}")
    value = provided.get(name, field.get("default"))
    if not (value is None and not required) and type(value) not in _TYPES[kind]:
        raise WorkflowError("invalid_input", f"invalid value for input {name}")
    return name, value


class Begin:
    async def run(self, params: dict[str, Json], state: RunState) -> dict[str, Json]:
        declared = params.get("inputs", [])
        if not isinstance(declared, list):
            raise WorkflowError("invalid_input_schema", "Begin inputs must be a list")
        result = {"query": state.system("query"), "files": state.system("files")}
        provided = state.inputs()
        for field in declared:
            if not isinstance(field, dict):
                raise WorkflowError("invalid_input_schema", "Begin input declarations must be objects")
            name, value = _input_value(field, provided)
            if name in result or name.startswith("sys."):
                raise WorkflowError("invalid_input_schema", f"reserved or repeated Begin input {name}")
            result[name] = value
        return result
