"""Bounded, versioned JSON DSL for an agent canvas."""

from __future__ import annotations

import json
import math
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from agent.registry import NodeKind, node_kind

type Json = None | bool | int | float | str | list[Json] | dict[str, Json]
type FrozenJson = None | bool | int | float | str | tuple[FrozenJson, ...] | Mapping[str, FrozenJson]

DSL_VERSION = 1
MAX_DSL_BYTES = 1024 * 1024
MAX_JSON_DEPTH = 48
MAX_JSON_VALUES = 65_536
MAX_SUBGRAPH_DEPTH = 4
MAX_NODES = 256
MAX_EDGES = 2048
MAX_IDENTIFIER_LENGTH = 128


class DSLError(ValueError):
    """A stable validation reason and the path to the invalid field."""

    def __init__(self, reason: str, path: str, message: str):
        self.reason = reason
        self.path = path
        super().__init__(f"{path}: {message}")


def _freeze(value: Json) -> FrozenJson:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _thaw(value: FrozenJson) -> Json:
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


def _frozen_object(value: dict[str, Json]) -> Mapping[str, FrozenJson]:
    return MappingProxyType({key: _freeze(item) for key, item in value.items()})


@dataclass(frozen=True, slots=True)
class ComponentSpec:
    kind: NodeKind
    name: str
    params: Mapping[str, FrozenJson]
    upstream: tuple[str, ...]
    downstream: tuple[str, ...]
    subgraph: CanvasDSL | None
    obj_metadata: Mapping[str, FrozenJson]
    metadata: Mapping[str, FrozenJson]

    def to_dict(self) -> dict[str, Json]:
        obj = {key: _thaw(value) for key, value in self.obj_metadata.items()}
        obj["component_name"] = self.name
        obj["params"] = _thaw(self.params)
        if self.subgraph is not None:
            obj["subgraph"] = self.subgraph.to_dict()
        return {
            **{key: _thaw(value) for key, value in self.metadata.items()},
            "obj": obj,
            "upstream": list(self.upstream),
            "downstream": list(self.downstream),
        }


@dataclass(frozen=True, slots=True)
class CanvasDSL:
    components: Mapping[str, ComponentSpec]
    entry_id: str
    order: tuple[str, ...]
    data: Mapping[str, FrozenJson]

    def to_dict(self) -> dict[str, Json]:
        return {
            **{key: _thaw(value) for key, value in self.data.items()},
            "components": {key: value.to_dict() for key, value in self.components.items()},
        }

    def to_json(self) -> str:
        return _encode(self.to_dict())


@dataclass(slots=True)
class _GraphLimits:
    nodes: int = 0
    edges: int = 0

    def add(self, nodes: int, edges: int, path: str) -> None:
        self.nodes += nodes
        self.edges += edges
        if self.nodes > MAX_NODES or self.edges > MAX_EDGES:
            raise DSLError("dsl_limit", path, "too many components or edges")


def _encode(value: Json) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True)


def _unique_object(pairs: list[tuple[str, Json]]) -> dict[str, Json]:
    result: dict[str, Json] = {}
    for key, value in pairs:
        if key in result:
            raise DSLError("invalid_dsl", "$", "duplicate JSON object key")
        result[key] = value
    return result


def _check_size(text: str) -> None:
    if len(text) > MAX_DSL_BYTES or len(text.encode("utf-8")) > MAX_DSL_BYTES:
        raise DSLError("dsl_limit", "$", "workflow definition exceeds the byte limit")


def _check_json(root: Json) -> None:
    pending = [(root, 0)]
    count = 0
    text_size = 0
    while pending:
        value, depth = pending.pop()
        count += 1
        if depth > MAX_JSON_DEPTH or count > MAX_JSON_VALUES:
            raise DSLError("dsl_limit", "$", "workflow definition is too large or deeply nested")
        if type(value) is dict:
            if any(type(key) is not str for key in value):
                raise DSLError("invalid_dsl", "$", "JSON object keys must be strings")
            text_size += sum(len(key) for key in value)
            children = value.values()
        elif type(value) is list:
            children = value
        else:
            if type(value) is str:
                text_size += len(value)
            elif value is not None and (
                type(value) not in (bool, int, float) or (type(value) is float and not math.isfinite(value))
            ):
                raise DSLError("invalid_dsl", "$", "workflow definitions contain only finite JSON values")
            children = ()
        if text_size > MAX_DSL_BYTES or count + len(pending) + len(children) > MAX_JSON_VALUES:
            raise DSLError("dsl_limit", "$", "workflow definition exceeds the JSON limits")
        pending.extend((child, depth + 1) for child in children)


def _object(value: Json, path: str) -> dict[str, Json]:
    if not isinstance(value, dict):
        raise DSLError("invalid_dsl", path, "expected a JSON object")
    return value


def _edges(value: Json, path: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise DSLError("invalid_dsl", path, "expected a list of component IDs")
    if len(value) != len(set(value)):
        raise DSLError("duplicate_edge", path, "component IDs must be unique")
    return tuple(value)


def _component(raw: Json, path: str, depth: int, limits: _GraphLimits, in_loop: bool) -> ComponentSpec:
    fields = _object(raw, path)
    obj = _object(fields.get("obj"), f"{path}.obj")
    name = obj.get("component_name")
    kind = node_kind(name) if isinstance(name, str) else None
    if kind is None:
        raise DSLError("unknown_component", f"{path}.obj.component_name", "unrecognized component type")
    if kind == NodeKind.EXIT_LOOP and not in_loop:
        raise DSLError("invalid_scope", path, "ExitLoop requires an enclosing Loop")
    upstream = _edges(fields.get("upstream"), f"{path}.upstream")
    downstream = _edges(fields.get("downstream"), f"{path}.downstream")
    if len(upstream) > MAX_NODES or len(downstream) > MAX_NODES:
        raise DSLError("dsl_limit", path, "too many edges")
    limits.add(1, len(downstream), path)
    subgraph = None
    if "subgraph" in obj:
        if kind not in (NodeKind.LOOP, NodeKind.ITERATION):
            raise DSLError("invalid_scope", f"{path}.obj.subgraph", "only Loop and Iteration contain a subgraph")
        subgraph = _graph(obj["subgraph"], f"{path}.obj.subgraph", depth + 1, limits, in_loop or kind == NodeKind.LOOP)
    return ComponentSpec(
        kind, name, _frozen_object(_object(obj.get("params", {}), f"{path}.obj.params")),
        upstream, downstream, subgraph,
        _frozen_object({key: value for key, value in obj.items() if key not in {"component_name", "params", "subgraph"}}),
        _frozen_object({key: value for key, value in fields.items() if key not in {"obj", "upstream", "downstream"}}),
    )


def _order(components: Mapping[str, ComponentSpec], path: str) -> tuple[str, ...]:
    for component_id, spec in components.items():
        node_path = f"{path}.{component_id}"
        targets = (*spec.upstream, *spec.downstream)
        if component_id in targets:
            raise DSLError("cycle", node_path, "a component links to itself")
        if any(target not in components for target in targets):
            raise DSLError("unknown_edge", node_path, "edge targets must belong to this graph")
    for component_id, spec in components.items():
        if any(component_id not in components[target].upstream for target in spec.downstream) or any(
            component_id not in components[target].downstream for target in spec.upstream
        ):
            raise DSLError("asymmetric_edge", f"{path}.{component_id}", "each edge needs matching upstream and downstream entries")

    incoming = {key: len(component.upstream) for key, component in components.items()}
    ready = deque(sorted(key for key, count in incoming.items() if count == 0))
    ordered: list[str] = []
    while ready:
        current = ready.popleft()
        ordered.append(current)
        for target in components[current].downstream:
            incoming[target] -= 1
            if not incoming[target]:
                ready.append(target)
    if len(ordered) != len(components):
        raise DSLError("cycle", path, "the component graph contains a cycle")
    return tuple(ordered)


def _graph(raw: Json, path: str, depth: int, limits: _GraphLimits, in_loop: bool) -> CanvasDSL:
    if depth > MAX_SUBGRAPH_DEPTH:
        raise DSLError("dsl_limit", path, "subgraphs are nested too deeply")
    definition = _object(raw, path)
    version = definition.get("version", DSL_VERSION)
    if type(version) is not int or version != DSL_VERSION:
        raise DSLError("unsupported_version", f"{path}.version", "unsupported DSL version")
    container_path = f"{path}.components"
    raw_components = _object(definition.get("components"), container_path)
    if len(raw_components) > MAX_NODES:
        raise DSLError("dsl_limit", container_path, "too many components")
    components: dict[str, ComponentSpec] = {}
    for component_id, content in raw_components.items():
        if not component_id or len(component_id) > MAX_IDENTIFIER_LENGTH:
            raise DSLError("invalid_dsl", container_path, "invalid component ID length")
        components[component_id] = _component(content, f"{container_path}.{component_id}", depth, limits, in_loop)
    order = _order(components, container_path)
    entries = [key for key, component in components.items() if component.kind == NodeKind.BEGIN]
    if len(entries) != 1 or components[entries[0]].upstream:
        raise DSLError("invalid_begin", container_path, "each graph requires one Begin with no inputs from other nodes")
    data = {"version": version, "history": [], "retrieval": {}, "globals": {}, "path": []}
    data.update({key: value for key, value in definition.items() if key != "components"})
    for field, expected in (("history", list), ("retrieval", dict), ("globals", dict), ("path", list)):
        if not isinstance(data[field], expected):
            raise DSLError("invalid_dsl", f"{path}.{field}", f"expected a JSON {expected.__name__}")
    return CanvasDSL(MappingProxyType(components), entries[0], order, _frozen_object(data))


def load_dsl(source: str | dict[str, Json]) -> CanvasDSL:
    """Decode a stored workflow without instantiating any runtime component."""
    try:
        if isinstance(source, str):
            _check_size(source)
            raw = json.loads(source, object_pairs_hook=_unique_object)
        else:
            raw = source
        _check_json(raw)
        _check_size(_encode(raw))
        definition = _graph(raw, "$", 0, _GraphLimits(), False)
        normalized = definition.to_dict()
        _check_json(normalized)
        _check_size(_encode(normalized))
        return definition
    except DSLError:
        raise
    except RecursionError as exc:
        raise DSLError("dsl_limit", "$", "workflow definition is nested too deeply") from exc
    except (UnicodeError, ValueError) as exc:
        raise DSLError("invalid_dsl", "$", "malformed workflow JSON") from exc
