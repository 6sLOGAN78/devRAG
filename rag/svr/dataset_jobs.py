"""Refresh bounded enrichment on existing source chunks without reparsing or reembedding."""
from __future__ import annotations

import json
import logging
import math
from dataclasses import replace

from api.db.database import DB, transaction
from api.db.models import DatasetJob, Document, Knowledgebase, Task
from api.db.models.base import current_timestamp_ms, timestamp_to_date
from api.db.services import dataset_job_service, document_metadata_service, index_sync_markers, task_service, tenant_model_service
from api.db.services import knowledgebase_service as datasets
from api.db.services.knowledgebase_service import embedding_dimensions
from api.db.services.task_service import TaskContext
from common.doc_store.doc_store_base import DocStoreError, OrderByExpr, index_name, vector_field
from rag.advanced_rag.raptor import Leaf, RaptorError, build_hierarchy
from rag.nlp.token_count import count_tokens
from rag.nlp.tokenizer import tokenize
from rag.parsers.deepdoc_client import DeepDocClient
from rag.svr.chunk_doc import manual_row
from rag.svr.control import TaskCancelled, TaskControl
from rag.svr.embedding import release_database_connection
from rag.svr.enrichment import ENRICHMENT_BATCH, MAX_ENRICHED_CHUNKS, EnrichedFeatures, parse_generated_metadata
from rag.svr.failure import TaskFailure
from rag.svr.pipeline import PipelineDeps, PipelineResult
from rag.utils.storage_base import StorageError

logger = logging.getLogger(__name__)
_DELETE_BATCH = 500


def _current(child: dataset_job_service.DatasetChild, control: TaskControl) -> None:
    control.check()
    fresh = dataset_job_service.load_child(child.task_id)
    if fresh is None or fresh.digest != child.digest or fresh.job_id != child.job_id:
        raise TaskCancelled("dataset job changed")


def _task_context(child: dataset_job_service.DatasetChild) -> TaskContext:
    with DB.connection_context():
        doc = Document.get_or_none((Document.id == child.doc_id) & (Document.kb_id == child.dataset_id))
    if doc is None:
        raise TaskCancelled("document deleted")
    return TaskContext(child.task_id, doc.id, child.dataset_id, child.tenant_id, 0, 1, child.digest, 0,
                       doc.name or "", doc.suffix or "", doc.location or "", int(doc.size or 0), "1", doc.status or "1",
                       doc.content_hash or "", doc.parser_id, child.config, "", doc.created_by, meta_fields=dict(doc.meta_fields or {}))


def _publish_metadata(child: dataset_job_service.DatasetChild, values: dict) -> dict:
    generated = document_metadata_service.validate_metadata(values)
    with DB.connection_context(), transaction():
        job = DatasetJob.select(DatasetJob.status).where(DatasetJob.id == child.job_id).for_update().first()
        doc = Document.select(Document.meta_fields, Document.content_hash, Document.status, Document.run).where(
            (Document.id == child.doc_id) & (Document.kb_id == child.dataset_id)).for_update().first()
        valid = (
            job is not None and job.status == "running" and doc is not None and doc.status == "1" and doc.run != "1"
            and (doc.content_hash or "") == child.content_hash
            and Task.select(Task.id).where((Task.id == child.task_id) & (Task.doc_id == child.job_id)).exists()
        )
        if not valid:
            raise TaskCancelled("dataset job changed before metadata publication")
        stored = dict(doc.meta_fields or {})
        human = document_metadata_service._current_user_fields(stored)
        candidate = {**human, "_generated": generated,
                     "_provenance": {key: f"generated:0000000000:{child.task_id}" for key in generated}}
        document_metadata_service.validate_metadata({**generated, **human})
        if len(json.dumps(candidate, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()) > document_metadata_service.MAX_BYTES:
            raise TaskFailure("embed", "file_too_large")
        now = current_timestamp_ms()
        Document.update(meta_fields=candidate, update_time=now, update_date=timestamp_to_date(now)).where(Document.id == child.doc_id).execute()
        index_sync_markers.mark_documents(child.dataset_id, [child.doc_id])
    return candidate


def run_refresh(child: dataset_job_service.DatasetChild, control: TaskControl, deps: PipelineDeps) -> PipelineResult:
    _current(child, control)
    ctx = _task_context(child)
    config = child.config
    name = index_name(child.tenant_id)
    condition = {"doc_id": child.doc_id, "must_not": {"removed_kwd": "Y"}}
    store = deps.doc_store
    result = store.search(["id", "content_with_weight", "tags_source_kwd", "tag_feas", "tags_kwd", "meta_fields_list", "generated_questions_kwd", "important_kwd", "question_tks"],
                          [], condition, [], OrderByExpr().asc("id"), 0, MAX_ENRICHED_CHUNKS + 1, name, [child.dataset_id])
    if result.total < 1 or result.total > MAX_ENRICHED_CHUNKS or len(result.hits) != result.total:
        raise TaskFailure("embed", "file_too_large" if result.total > MAX_ENRICHED_CHUNKS else "no_readable_text")
    rows = result.hits
    texts = [row.get("content_with_weight") for row in rows]
    if any(not isinstance(text, str) or not text.strip() for text in texts):
        raise TaskFailure("embed", "no_readable_text")
    release_database_connection()
    enriched = [EnrichedFeatures() for _ in rows]
    keyword_count, question_count = config.get("auto_keywords", 0), config.get("auto_questions", 0)
    if keyword_count or question_count:
        if type(keyword_count) is not int or not 0 <= keyword_count <= 32 or type(question_count) is not int or not 0 <= question_count <= 16:
            raise TaskFailure("embed", "provider_refused")
        model_id = tenant_model_service.get_defaults(child.tenant_id).chat
        if not model_id:
            raise TaskFailure("embed", "model_unavailable")
        for start in range(0, len(rows), ENRICHMENT_BATCH):
            _current(child, control)
            batch = deps.embedder.enrich(texts[start:start + ENRICHMENT_BATCH], model_id, keyword_count, question_count, ctx, control)
            enriched[start:start + len(batch)] = batch
    labels = None
    if config.get("auto_tags"):
        allowed, model_id = config.get("allowed_tags"), config.get("tag_model_id")
        if not isinstance(allowed, list) or not allowed or not isinstance(model_id, str) or not model_id:
            raise TaskFailure("embed", "model_unavailable")
        labels = []
        for start in range(0, len(rows), ENRICHMENT_BATCH):
            _current(child, control)
            labels.extend(deps.embedder.generate_tags(texts[start:start + ENRICHMENT_BATCH], model_id, allowed, ctx, control))
    metadata = None
    if config.get("auto_metadata"):
        schema, model_id = config.get("metadata_schema"), config.get("metadata_model_id")
        if not isinstance(schema, list) or not schema or not isinstance(model_id, str) or not model_id:
            raise TaskFailure("embed", "model_unavailable")
        values = {}
        for start in range(0, len(rows), ENRICHMENT_BATCH):
            _current(child, control)
            values.update(deps.embedder.generate_metadata(texts[start:start + ENRICHMENT_BATCH], model_id, schema, ctx, control))
        parse_generated_metadata(json.dumps({"metadata": values}, ensure_ascii=False), schema)
        metadata = values
    for i, row in enumerate(rows):
        _current(child, control)
        fields = {}
        if keyword_count or question_count:
            fields["important_kwd"] = list(enriched[i].keywords)
            fields["important_tks"] = " ".join(tokenize(" ".join(enriched[i].keywords)))
            fields["generated_questions_kwd"] = list(enriched[i].questions)
            fields["question_tks"] = " ".join(tokenize(" ".join(enriched[i].questions)))
        if labels is not None:
            weight = 1 / math.sqrt(len(labels[i])) if labels[i] else 0
            fields.update({"tag_feas": {label: weight for label in labels[i]}, "tags_kwd": list(labels[i]), "tags_source_kwd": "generated"})
        if fields and not store.update({"id": row["id"], "doc_id": child.doc_id}, fields, name, child.dataset_id):
            raise TaskFailure("index", "index_unavailable")
        task_service.set_progress(child.task_id, (i + 1) / (len(rows) + 1), f"Refreshed {i + 1} of {len(rows)} chunks.")
    if metadata is not None:
        _current(child, control)
        stored = _publish_metadata(child, metadata)
        if not document_metadata_service.write_index_metadata(store, child.tenant_id, child.dataset_id, child.doc_id, stored):
            raise TaskFailure("index", "index_unavailable")
        with DB.connection_context():
            index_sync_markers.clear_documents([child.doc_id])
    deps.embedder.forget(child.task_id)
    return PipelineResult(tuple(row["id"] for row in rows), len(rows), 0, 0, 0)


def _dataset_pagerank(child: dataset_job_service.DatasetChild) -> int:
    """The rank summaries inherit; a PageRank change waits for this job, so it cannot move before publication (audit R3 IN-03)."""
    with DB.connection_context():
        return int(Knowledgebase.select(Knowledgebase.pagerank).where(Knowledgebase.id == child.dataset_id).scalar() or 0)


def _earlier_raptor_jobs(child: dataset_job_service.DatasetChild) -> list[str]:
    """Every other RAPTOR job of the dataset; only one dataset job runs at a time, so these are all superseded."""
    with DB.connection_context():
        return [job.id for job in DatasetJob.select(DatasetJob.id).where(
            (DatasetJob.kb_id == child.dataset_id) & (DatasetJob.job_type == "raptor") & (DatasetJob.id != child.job_id))]


def _drop_earlier_generations(store, name: str, child: dataset_job_service.DatasetChild) -> None:
    """Remove the summary rows of superseded generations once this one is published; a refused delete fails the run."""
    earlier = _earlier_raptor_jobs(child)
    for start in range(0, len(earlier), _DELETE_BATCH):
        try:
            store.delete({"origin_kwd": "raptor", "raptor_job_id_kwd": earlier[start:start + _DELETE_BATCH]}, name, child.dataset_id)
        except DocStoreError:
            raise TaskFailure("index", "index_unavailable") from None


def _drop_rows(store, name: str, child: dataset_job_service.DatasetChild, ids: list[str]) -> None:
    """Best effort on a path that is already failing: the rows stay hidden by the read-time gate if this delete fails."""
    try:
        store.delete({"id": ids, "raptor_job_id_kwd": child.job_id}, name, child.dataset_id)
    except DocStoreError:
        logger.warning("unpublished RAPTOR rows could not be removed", extra={"job": child.job_id, "rows": len(ids)})


def run_raptor(child: dataset_job_service.DatasetChild, control: TaskControl, deps: PipelineDeps) -> PipelineResult:
    """Build one complete, source-bound generation from existing indexed leaves."""
    _current(child, control)
    model_id = child.config.get("raptor_model_id")
    embedding_id = child.config.get("embedding_model_id")
    if not isinstance(model_id, str) or not model_id or not isinstance(embedding_id, str) or not embedding_id:
        raise TaskFailure("embed", "model_unavailable")
    dimension = embedding_dimensions(child.tenant_id).get(embedding_id)
    if type(dimension) is not int or not 2 <= dimension <= 4096:
        raise TaskFailure("embed", "model_unavailable")
    field = vector_field(dimension)
    store, name = deps.doc_store, index_name(child.tenant_id)
    result = store.search(["id", "doc_id", "content_with_weight", field], [],
                          {"doc_id": list(child.source_doc_ids), "must_not": {"removed_kwd": "Y", "origin_kwd": "raptor"}},
                          [], OrderByExpr().asc("id"), 0, 201, name, [child.dataset_id])
    if not 2 <= result.total <= 200 or len(result.hits) != result.total:
        raise TaskFailure("embed", "file_too_large" if result.total > 200 else "no_readable_text")
    if any(row.get("doc_id") not in child.source_doc_ids or not isinstance(row.get("content_with_weight"), str)
           or not row["content_with_weight"].strip() or not isinstance(row.get(field), list) for row in result.hits):
        raise TaskFailure("embed", "no_readable_text")
    leaves = [Leaf(str(row["id"]), str(row["doc_id"]), row["content_with_weight"], tuple(row[field])) for row in result.hits]
    ctx = replace(_task_context(child), embd_id=embedding_id, parser_id="raptor")
    native = DeepDocClient(deps.settings.deepdoc)

    def summarize(texts: list[str], level: int) -> str:
        _current(child, control)
        return deps.embedder.summarize_raptor(texts, level, model_id, ctx, control)

    def embed(texts: list[str]) -> list[list[float]]:
        _current(child, control)
        if any(count_tokens(text) > 2048 for text in texts):
            raise TaskFailure("embed", "chunk_too_long")
        return deps.embedder.encode(texts, ctx, control, dimension)

    def cluster(vectors: list[list[float]], seed: int) -> list[list[int]]:
        _current(child, control)
        release_database_connection()
        return native.raptor_clusters(vectors, seed)

    try:
        summaries = build_hierarchy(leaves, child.job_digest, summarize, embed, native=cluster)
    except RaptorError:
        raise TaskFailure("embed", "provider_refused") from None
    _current(child, control)
    if not summaries:
        raise TaskFailure("embed", "no_readable_text")
    pagerank = _dataset_pagerank(child)
    rows = []
    for summary in summaries:
        row = manual_row(summary.text, doc_id=child.doc_id, kb_id=child.dataset_id, doc_name=ctx.doc_name,
                         vector=list(summary.vector), enabled=True, token_num=count_tokens(summary.text), pagerank=pagerank)
        row.update(id=summary.chunk_id, task_id=child.task_id, origin_kwd="raptor",
                   raptor_job_id_kwd=child.job_id, raptor_generation_kwd=child.job_digest,
                   raptor_level_int=summary.level, raptor_child_ids_kwd=list(summary.child_ids),
                   raptor_leaf_ids_kwd=list(summary.leaf_ids))
        rows.append(row)
    from api.db.services.dataset_artifact_service import persist_raptor_artifact

    with datasets._named_lock(datasets.upload_lock_name(child.dataset_id), 10, "another dataset change is running"):
        _current(child, control)
        try:
            if store.insert(rows, name, child.dataset_id):
                raise TaskFailure("index", "index_unavailable")
            try:
                persist_raptor_artifact(deps.settings, child, rows, [leaf.chunk_id for leaf in leaves])
            except StorageError:
                raise TaskFailure("index", "storage_unavailable") from None
            except ValueError:
                raise TaskFailure("index", "file_too_large") from None
            _current(child, control)
            _drop_earlier_generations(store, name, child)
        except BaseException:
            # An unpublished generation leaves no summary text behind (audit R3 CR-03).
            _drop_rows(store, name, child, [row["id"] for row in rows])
            raise
    deps.embedder.forget(child.task_id)
    return PipelineResult(tuple(row["id"] for row in rows), len(rows), 0, 0, 0)
