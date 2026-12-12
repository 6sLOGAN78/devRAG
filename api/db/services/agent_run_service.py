"""Execute a pinned agent session through the workflow graph."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from uuid import uuid4

from agent.canvas import Graph
from agent.component.llm import Generate
from agent.component.message import Message, generation_source
from agent.dsl import CanvasDSL, ComponentSpec, DSLError, Json, load_dsl
from agent.registry import NodeKind
from agent.state import RunInputs, WorkflowError
from agent.tools.retrieval import Retrieval
from api.db.database import DB, transaction
from api.db.models import API4Conversation
from api.db.models.base import current_timestamp_ms
from api.db.services import agent_session_service, conversation_service
from api.db.services.auth_service import Principal
from api.db.services.canvas_replica_service import load_version
from api.db.services.canvas_service import agent_not_found, load_agent
from api.db.services.dialog_rules import is_id
from api.db.services.service_errors import Kind, ServiceError
from api.db.services.tenant_scope import ActingScope, scope_for_tenant
from api.utils.blocking import DB_EXECUTOR, run_blocking
from common.settings import Settings

logger = logging.getLogger(__name__)
_IO_TIMEOUT = 10
_OUTPUT_FIELDS = {
    NodeKind.BEGIN: ("query",),
    NodeKind.RETRIEVAL: ("total",),
    NodeKind.LLM: ("content",),
    NodeKind.MESSAGE: ("answer",),
}
_INPUT_FIELDS = {
    NodeKind.BEGIN: (),
    NodeKind.RETRIEVAL: ("query", "question", "dataset_ids"),
    NodeKind.LLM: ("question", "model_id"),
    NodeKind.MESSAGE: ("text",),
}


@dataclass(frozen=True, slots=True)
class AgentTurn:
    settings: Settings
    principal: Principal
    scope: ActingScope
    canvas: CanvasDSL
    agent_id: str
    version_id: str
    session_id: str
    message_id: str
    question: str


def _session(principal: Principal, agent_id: str, session_id: str, *, locked: bool = False) -> API4Conversation:
    if not is_id(session_id):
        raise agent_not_found()
    query = API4Conversation.select().where(
        (API4Conversation.id == session_id) & (API4Conversation.dialog_id == agent_id) &
        (API4Conversation.user_id == principal.user_id) & (API4Conversation.source == "agent")
    )
    row = (query.for_update() if locked else query).first()
    if row is None:
        raise agent_not_found()
    return row


def prepare(settings: Settings, principal: Principal, agent_id: str, question: str, session_id: str | None) -> AgentTurn:
    question = question.strip()
    if not question or len(question) > settings.chat.max_question_chars:
        raise ServiceError(Kind.INVALID, "question_invalid", "question is empty or too long")
    with DB.connection_context():
        agent = load_agent(principal, agent_id)
        scope = scope_for_tenant(principal, agent.tenant_id)
    if scope is None:
        raise agent_not_found()
    conversation_service.chat_rate_guard(settings, scope.tenant_id, principal.user_id)
    if session_id is None:
        session_id = agent_session_service.create_session(principal, agent_id, question[:60])["id"]
    with DB.connection_context():
        agent = load_agent(principal, agent_id)
        session = _session(principal, agent_id, session_id)
        version_id = session.dsl.get("version_id") if isinstance(session.dsl, dict) else None
        if not is_id(version_id):
            raise agent_not_found()
        version = load_version(agent, version_id)
    try:
        canvas = load_dsl(version.dsl)
    except DSLError as exc:
        raise ServiceError(Kind.INVALID, "workflow_invalid", "the saved workflow definition is invalid") from exc
    return AgentTurn(settings, principal, scope, canvas, agent.id, version.id, session_id, uuid4().hex, question)


def _turn_count(turn: AgentTurn) -> int:
    with DB.connection_context():
        load_agent(turn.principal, turn.agent_id)
        return _session(turn.principal, turn.agent_id, turn.session_id).round


def _persist(turn: AgentTurn, answer: Json, reference: Json) -> None:
    with DB.connection_context(), transaction():
        load_agent(turn.principal, turn.agent_id)
        session = _session(turn.principal, turn.agent_id, turn.session_id, locked=True)
        messages = list(session.message) if isinstance(session.message, list) else []
        messages.extend((
            {"role": "user", "content": turn.question},
            {
                "id": turn.message_id, "role": "assistant", "content": answer, "reference": reference,
                "version_id": turn.version_id, "created_at": current_timestamp_ms(),
            },
        ))
        session.message = messages[-turn.settings.chat.max_session_messages:]
        session.round += 1
        session.save(only=[API4Conversation.message, API4Conversation.round, API4Conversation.update_time, API4Conversation.update_date])


def _event(turn: AgentTurn, kind: str, sequence: int, data: dict[str, Json]) -> dict[str, Json]:
    return {
        "type": kind, "session_id": turn.session_id, "message_id": turn.message_id, "created_at": current_timestamp_ms(),
        "data": {**data, "sequence": sequence, "run_id": turn.message_id},
    }


def _public_values(kind: NodeKind, values: dict[str, Json], *, start: bool) -> dict[str, Json]:
    fields = (_INPUT_FIELDS if start else _OUTPUT_FIELDS).get(kind, ())
    return {key: values[key] for key in fields if key in values}


async def _acquire(turn: AgentTurn) -> conversation_service.TurnLock:
    pending = asyncio.create_task(run_blocking(DB_EXECUTOR, conversation_service.acquire_turn, turn.settings, turn.session_id, timeout=_IO_TIMEOUT))
    try:
        return await asyncio.shield(pending)
    except asyncio.CancelledError:
        try:
            lease = await pending
        except ServiceError:
            pass
        else:
            await run_blocking(DB_EXECUTOR, lease.release, timeout=_IO_TIMEOUT)
        raise


async def _run(turn: AgentTurn, emit: Callable[[str, dict[str, Json]], Awaitable[None]]) -> dict[str, Json]:
    sources: dict[str, dict[str, Json]] = {}
    message_sources = {
        generation_source(spec.params.get("text"))
        for spec in turn.canvas.components.values() if spec.kind == NodeKind.MESSAGE
    }
    component_ids = {id(spec): key for key, spec in turn.canvas.components.items()}
    resolved_inputs: dict[str, dict[str, Json]] = {}
    answer: Json = ""
    reference: Json = {"chunks": [], "doc_aggs": []}

    async def delta(text: str) -> None:
        await emit("message", {"answer": text, "final": False, "delta": True})

    async def observe(kind: str, component_id: str, spec: ComponentSpec, values: dict[str, Json], elapsed: int) -> None:
        nonlocal answer, reference
        start = kind == "node_started"
        data: dict[str, Json] = {
            "component_id": component_id, "component_name": spec.name, "component_type": spec.kind.value.lower(),
            "invocation_id": f"{turn.message_id}:{component_id}", "thoughts": "",
        }
        public = _public_values(spec.kind, values, start=start)
        if start:
            resolved_inputs[component_id] = public
            data["inputs"] = public
        else:
            data["inputs"] = resolved_inputs.pop(component_id)
            data["outputs"] = public
            data["elapsed_time"] = elapsed
        await emit(kind, data)
        if not start and spec.kind == NodeKind.MESSAGE:
            answer, reference = values["answer"], values["reference"]
            await emit("message", {"component_id": component_id, "answer": answer, "reference": reference, "final": True})

    try:
        graph = Graph(turn.canvas, factories={
            NodeKind.RETRIEVAL: lambda spec: Retrieval(turn.settings, turn.principal, turn.scope, sources),
            NodeKind.LLM: lambda spec: Generate(turn.settings, turn.scope.tenant_id, sources, delta if component_ids[id(spec)] in message_sources else None),
            NodeKind.MESSAGE: lambda spec: Message(generation_source(spec.params.get("text"))),
        })
        lease = await _acquire(turn)
        try:
            async with asyncio.timeout(turn.settings.chat.stream_deadline_seconds):
                turns = await run_blocking(DB_EXECUTOR, _turn_count, turn, timeout=_IO_TIMEOUT)
                await graph.run(RunInputs(turn.question, turn.principal.user_id, turns), observe=observe)
                await run_blocking(DB_EXECUTOR, lease.renew, timeout=_IO_TIMEOUT)
                await run_blocking(DB_EXECUTOR, _persist, turn, answer, reference, timeout=_IO_TIMEOUT)
        finally:
            await run_blocking(DB_EXECUTOR, lease.release, timeout=_IO_TIMEOUT)
    except TimeoutError as exc:
        raise ServiceError(Kind.TIMEOUT, "workflow_timeout", "workflow deadline exceeded") from exc
    except WorkflowError as exc:
        raise ServiceError(Kind.INVALID, exc.reason, "workflow execution failed", data={"component_id": exc.component_id}) from exc
    return {"status": "complete", "answer": answer, "reference": reference, "version_id": turn.version_id}


async def events(turn: AgentTurn) -> AsyncIterator[dict[str, Json]]:
    event_queue: asyncio.Queue[tuple[str, dict[str, Json]]] = asyncio.Queue(maxsize=16)

    async def emit(kind: str, payload: dict[str, Json]) -> None:
        await event_queue.put((kind, payload))

    sequence = 1
    yield _event(turn, "workflow_started", sequence, {"version_id": turn.version_id})
    work = asyncio.create_task(_run(turn, emit))
    receive: asyncio.Task[tuple[str, dict[str, Json]]] | None = None
    try:
        while not work.done() or not event_queue.empty():
            receive = asyncio.create_task(event_queue.get())
            done, _ = await asyncio.wait((work, receive), return_when=asyncio.FIRST_COMPLETED)
            if receive in done:
                kind, data = receive.result()
                sequence += 1
                yield _event(turn, kind, sequence, data)
            else:
                receive.cancel()
                await asyncio.gather(receive, return_exceptions=True)
        try:
            result = work.result()
        except ServiceError as exc:
            result = {"status": "failed", "error_kind": exc.kind.value, "reason": exc.reason, "version_id": turn.version_id}
            if exc.data and "component_id" in exc.data:
                result["component_id"] = exc.data["component_id"]
        except Exception as exc:
            logger.error("agent run failed session=%s error=%s", turn.session_id, type(exc).__name__)
            result = {"status": "failed", "error_kind": Kind.UNAVAILABLE.value, "reason": "workflow_failed", "version_id": turn.version_id}
        yield _event(turn, "workflow_finished", sequence + 1, result)
    finally:
        pending = [task for task in (receive, work) if task is not None]
        for task in pending:
            if not task.done():
                task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
