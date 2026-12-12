"""Model-backed Generate component with scoped citation context."""
from __future__ import annotations

import math
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from typing import Any

from agent.dsl import Json
from agent.state import RunState, WorkflowError
from api.db.services import tenant_model_service
from api.db.services.llm_service import LLMBundle
from api.utils.blocking import DB_EXECUTOR, run_blocking
from common.settings import Settings
from rag.llm.model_meta import lookup
from rag.nlp.token_count import count_tokens
from rag.prompts.citations import canonicalise
from rag.prompts.generator import CITATION_RULES, ContextChunk, assemble_prompt, build_context, token_budget

_MAX_OUTPUT_CHARS = 128_000


def _get_bundle(settings: Settings, tenant_id: str, model_id: str | None) -> LLMBundle:
    selected = model_id or tenant_model_service.get_defaults(tenant_id).chat
    return LLMBundle(tenant_id, selected, "chat", settings=settings)


def _context_rows(value: Json, sources: dict[str, dict[str, Json]]) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise WorkflowError("invalid_node_input", "Generate context must contain Retrieval chunks")
    rows = []
    for item in value:
        key = item.get("chunk_id") if isinstance(item, dict) else None
        if not isinstance(key, str) or key not in sources:
            raise WorkflowError("invalid_node_input", "Generate context must contain Retrieval chunks from this run")
        rows.append(sources[key])
    return rows


def _context_chunk(row: dict[str, Any]) -> ContextChunk:
    positions = row.get("positions", [])
    page = positions[0]["page"] if positions else None
    return ContextChunk(
        row["chunk_id"], row["doc_id"], row["doc_name"], row["dataset_id"], page,
        row["content"], row["similarity"], row["term_similarity"], row["vector_similarity"],
        row.get("rerank_similarity"), positions, row.get("page_sizes"),
    )


def _parameters(params: dict[str, Json], default_question: Json) -> tuple[str, str, str | None, dict[str, Any]]:
    question = params.get("question", default_question)
    prompt, model_id = params.get("prompt", ""), params.get("model_id")
    if not isinstance(prompt, str) or not isinstance(question, str) or not question.strip() or len(prompt) > 8000 or len(question) > 8000:
        raise WorkflowError("invalid_node_input", "Generate requires a valid question and prompt")
    if model_id is not None and (not isinstance(model_id, str) or not model_id.strip()):
        raise WorkflowError("invalid_node_input", "Generate model binding is invalid")
    config: dict[str, Any] = {}
    if "max_tokens" in params:
        tokens = params["max_tokens"]
        if type(tokens) is not int or not 1 <= tokens <= 8192:
            raise WorkflowError("invalid_node_input", "Generate max_tokens must be between 1 and 8192")
        config["max_tokens"] = tokens
    if "temperature" in params:
        temperature = params["temperature"]
        if type(temperature) not in (int, float) or not math.isfinite(temperature) or not 0 <= temperature <= 2:
            raise WorkflowError("invalid_node_input", "Generate temperature must be between 0 and 2")
        config["temperature"] = temperature
    return question, prompt, model_id, config


class Generate:
    def __init__(
        self, settings: Settings, tenant_id: str, sources: dict[str, dict[str, Json]], delta: Callable[[str], Awaitable[None]] | None,
    ) -> None:
        self.settings = settings
        self.tenant_id = tenant_id
        self.sources = sources
        self.delta = delta

    async def run(self, params: dict[str, Json], state: RunState) -> dict[str, Json]:
        question, instruction, model_id, config = _parameters(params, state.system("query"))
        rows = _context_rows(params.get("context"), self.sources)
        if params.get("context") is not None and not rows:
            return {"content": "I could not find relevant information in the selected datasets.", "reference": {"chunks": [], "doc_aggs": []}}
        bundle = await run_blocking(DB_EXECUTOR, _get_bundle, self.settings, self.tenant_id, model_id, timeout=10)
        meta = lookup(bundle.provider, bundle.model)
        config["max_tokens"] = min(config.get("max_tokens", 512), meta.max_completion_tokens)
        context_limit = min(meta.max_tokens, bundle.context_tokens or meta.max_tokens)
        fixed_tokens = count_tokens(instruction) + count_tokens(question) + count_tokens(CITATION_RULES)
        if fixed_tokens + config["max_tokens"] + 256 >= context_limit:
            raise WorkflowError("invalid_node_input", "Generate inputs exceed the model context budget")
        context = build_context([_context_chunk(row) for row in rows], token_budget(context_limit, fixed_tokens, 0, config["max_tokens"]))
        if rows and not context.used:
            raise WorkflowError("invalid_node_input", "retrieved content exceeds the model context budget")
        prompt = assemble_prompt(instruction, context.text, [], question, config)
        pieces: list[str] = []
        length = 0
        async with aclosing(bundle.async_chat_streamly(prompt.system, prompt.messages, config)) as stream:
            async for text in stream:
                length += len(text)
                if length > _MAX_OUTPUT_CHARS:
                    raise WorkflowError("output_limit", "generated answer exceeded its output limit")
                pieces.append(text)
                if self.delta is not None:
                    await self.delta(text)
        chunks = [{"index": i, **self.sources[chunk.chunk_id]} for i, chunk in enumerate(context.used)]
        groups: dict[str, dict[str, Any]] = {}
        for chunk in context.used:
            group = groups.setdefault(chunk.doc_id, {"doc_id": chunk.doc_id, "doc_name": chunk.doc_name, "count": 0})
            group["count"] += 1
        return {"content": canonicalise("".join(pieces), len(chunks)), "reference": {"chunks": chunks, "doc_aggs": list(groups.values())}}
