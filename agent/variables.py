"""Resolve graph references as JSON values or formatted text."""
import json
import re
from collections.abc import Mapping

from agent.dsl import FrozenJson, Json
from agent.state import RunState, WorkflowError

_REFERENCE = re.compile(r"\{([A-Za-z0-9_.-]+)\.([A-Za-z0-9_-]+)\}")


def _value(match: re.Match[str], state: RunState) -> Json:
    try:
        return state.value(match[1], match[2])
    except KeyError as exc:
        raise WorkflowError("unresolved_variable", f"workflow reference {match[0]} has no value") from exc


def _text(match: re.Match[str], state: RunState) -> str:
    value = _value(match, state)
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def resolve(value: FrozenJson, state: RunState) -> Json:
    if isinstance(value, Mapping):
        return {key: resolve(item, state) for key, item in value.items()}
    if isinstance(value, tuple):
        return [resolve(item, state) for item in value]
    if isinstance(value, str):
        exact = _REFERENCE.fullmatch(value)
        if exact:
            return _value(exact, state)
        return _REFERENCE.sub(lambda match: _text(match, state), value)
    return value
