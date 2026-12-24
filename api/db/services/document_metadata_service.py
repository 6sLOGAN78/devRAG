"""Validation and deterministic summaries for user-controlled document metadata."""
from __future__ import annotations

import json
import logging
import math
import re
import time
import unicodedata
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from api.db.database import DB
from api.db.models import Document, Task
from api.db.models.base import current_timestamp_ms, timestamp_to_date
from api.db.services import index_sync_markers
from api.db.services.auth_service import Principal
from api.db.services.document_service import authorize_upload
from api.db.services.knowledgebase_service import _named_lock, load_visible_dataset, require_no_running_job, upload_lock_name
from api.db.services.parser_config import ParserConfig
from api.db.services.service_errors import Kind, ServiceError
from api.db.services.tenant_scope import can_remove_document
from api.utils import reasons
from common.doc_store.doc_store_base import DocStoreError, index_name
from common.settings import Settings
from rag.utils.es_conn import get_doc_store

MAX_FIELDS = 32
MAX_BYTES = 16 * 1024
MAX_ARRAY = 32
MAX_STRING = 4096
MAX_VALUES_PER_FIELD = 10000
VALUE_PAGE_SIZE = 100
MAX_DOCUMENTS = 100
MAX_INDEX_ROWS = 10000
MAX_AGGREGATE_BYTES = 8 * 1024 * 1024
MAX_DATASETS = 32
DEADLINE_SECONDS = 30
INDEX_FIELD = "meta_fields_list"  # Existing mapping stores *_list as unindexed source text.
_ID = re.compile(r"[0-9a-f]{32}\Z")
_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}\Z")
_RESERVED = frozenset({"provenance", "source", "generation", "generated", "internal"})

logger = logging.getLogger(__name__)


def _key(value: object) -> str:
    if not isinstance(value, str) or not _KEY.fullmatch(value):
        raise ValueError("invalid metadata key")
    key = value.casefold()
    if key in _RESERVED or key.startswith("internal_") or key.startswith("generated_"):
        raise ValueError("reserved metadata key")
    return key


def _scalar(value: object) -> str | int | float | bool | None:
    if value is None or isinstance(value, (str, bool)):
        if isinstance(value, str) and (len(value) > MAX_STRING or any(unicodedata.category(c) == "Cc" and c not in "\t\n" for c in value)):
            raise ValueError("invalid metadata text")
        return value
    if isinstance(value, (int, float)):
        try:
            if math.isfinite(value) and len(str(value)) <= 64:
                return value
        except (OverflowError, ValueError):
            pass
    raise ValueError("invalid metadata value")


def validate_metadata(value: object) -> dict[str, Any]:
    if not isinstance(value, Mapping) or len(value) > MAX_FIELDS:
        raise ValueError("invalid metadata fields")
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in value.items():
        key = _key(raw_key)
        if key in normalized:
            raise ValueError("duplicate metadata key")
        if isinstance(raw_value, list):
            if len(raw_value) > MAX_ARRAY:
                raise ValueError("metadata array too large")
            items = [_scalar(item) for item in raw_value]
            if any(not isinstance(item, str) for item in items):
                raise ValueError("metadata arrays must contain text")
            normalized[key] = items
        else:
            normalized[key] = _scalar(raw_value)
    if len(json.dumps(normalized, ensure_ascii=False, separators=(",", ":")).encode()) > MAX_BYTES:
        raise ValueError("metadata too large")
    return dict(sorted(normalized.items()))


def merge_metadata(old: object, incoming: object, *, mode: str) -> dict[str, Any]:
    if mode not in {"merge", "replace"}:
        raise ValueError("invalid metadata mode")
    current = validate_metadata(old)
    change = validate_metadata(incoming)
    return validate_metadata({**current, **change} if mode == "merge" else change)


def flatten_metadata(rows: list[object], *, page: int = 1) -> list[dict[str, Any]]:
    if type(page) is not int or not 1 <= page <= 100:
        raise ValueError("invalid metadata page")
    if len(rows) > 10000:
        raise ValueError("too many metadata rows")
    values: dict[str, dict[str, Any]] = {}
    types: dict[str, str] = {}
    for row in rows:
        for name, value in validate_metadata(row).items():
            kind = "string_array" if isinstance(value, list) else "null" if value is None else "boolean" if isinstance(value, bool) else "number" if isinstance(value, (int, float)) else "string"
            types[name] = kind if name not in types or types[name] == kind else "mixed"
            encoded = json.dumps(value, sort_keys=True, ensure_ascii=False)
            bucket = values.setdefault(name, {})
            bucket[encoded] = value
            if len(bucket) > MAX_VALUES_PER_FIELD:
                raise ValueError("too many metadata values")
            if len(values) > MAX_FIELDS:
                raise ValueError("too many metadata fields")
    start = (page - 1) * VALUE_PAGE_SIZE
    def ordered_keys(name: str) -> list[str]:
        kind = types[name]
        if kind in {"number", "boolean", "string"}:
            return sorted(values[name], key=lambda key: (values[name][key], key))
        if kind == "string_array":
            return sorted(values[name], key=lambda key: (tuple(values[name][key]), key))
        return sorted(values[name])
    return [{"name": name, "type": types[name], "total": len(values[name]), "values": [values[name][key] for key in ordered_keys(name)[start:start + VALUE_PAGE_SIZE]]} for name in sorted(values)]


def _invalid(message: str = "the metadata selection is not valid") -> ServiceError:
    return ServiceError(Kind.INVALID, reasons.FIELDS_INVALID, message)


def _unavailable() -> ServiceError:
    return ServiceError(Kind.UNAVAILABLE, reasons.INDEX_UNAVAILABLE, "the search index is not available, try again shortly")


def _ids(raw: object, limit: int) -> list[str]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= limit or any(not isinstance(v, str) or _ID.fullmatch(v) is None for v in raw) or len(set(raw)) != len(raw):
        raise _invalid()
    return raw


def _current_user_fields(stored: object) -> dict[str, Any]:
    if not isinstance(stored, dict):
        raise _invalid("stored metadata is invalid")
    if any(not isinstance(key, str) for key in stored):
        raise _invalid("stored metadata is invalid")
    return validate_metadata({key: value for key, value in stored.items() if not key.startswith("_")})


def effective_metadata(stored: object) -> dict[str, Any]:
    """Public values: a human field always wins over the generated copy."""
    human = _current_user_fields(stored)
    generated = stored.get("_generated", {})
    generated = validate_metadata(generated)
    return validate_metadata({**generated, **human})


def metadata_provenance(stored: object) -> dict[str, str]:
    human = _current_user_fields(stored)
    generated = validate_metadata(stored.get("_generated", {}))
    return {key: "human" if key in human else "generated" for key in sorted(set(human) | set(generated))}


def publish_generated_metadata(ctx: Any, values: dict[str, Any]) -> dict[str, Any]:
    """Publish checked model output only while this task owns a running document."""
    generated = validate_metadata(values)
    with DB.connection_context(), DB.atomic():
        doc = Document.select(Document.id, Document.kb_id, Document.run, Document.meta_fields).where(
            (Document.id == ctx.doc_id) & (Document.kb_id == ctx.dataset_id)
        ).for_update().first()
        if doc is None or doc.run != "1" or not Task.select(Task.id).where((Task.id == ctx.task_id) & (Task.doc_id == ctx.doc_id)).exists():
            raise ServiceError(Kind.CONFLICT, reasons.PARSE_RUNNING, "the parse task changed before metadata publication")
        stored = dict(doc.meta_fields or {})
        human = _current_user_fields(stored)
        previous = validate_metadata(stored.get("_generated", {}))
        origins = stored.get("_provenance", {})
        if not isinstance(origins, dict):
            raise ValueError("stored provenance is invalid")
        origins = dict(origins)
        if len(origins) > MAX_FIELDS or any(not isinstance(key, str) or not _KEY.fullmatch(key) or not isinstance(value, str) or len(value) > 128 for key, value in origins.items()):
            raise ValueError("stored provenance is invalid")
        # A new parse replaces prior task rows. Drop their generated fields before adding this run's results.
        prior_ids = {origin.rsplit(":", 1)[-1] for origin in origins.values() if origin.startswith("generated:")}
        current_ids = {row.id for row in Task.select(Task.id).where(Task.id.in_(prior_ids))} if prior_ids else set()
        for key, origin in list(origins.items()):
            if origin.rsplit(":", 1)[-1] not in current_ids:
                previous.pop(key, None)
                origins.pop(key, None)
        candidate = f"generated:{ctx.from_page:010d}:{ctx.task_id}"
        for key, value in generated.items():
            if key not in origins or candidate < origins[key]:
                previous[key] = value
                origins[key] = candidate
        updated = {**human, "_generated": previous, "_provenance": origins}
        validate_metadata({**previous, **human})
        if len(json.dumps(updated, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()) > MAX_BYTES:
            raise ValueError("metadata too large")
        stamp = current_timestamp_ms()
        if Document.update(meta_fields=updated, update_time=stamp, update_date=timestamp_to_date(stamp)).where(
            (Document.id == ctx.doc_id) & (Document.kb_id == ctx.dataset_id) & (Document.run == "1")
        ).execute() != 1:
            raise ServiceError(Kind.CONFLICT, reasons.PARSE_RUNNING, "the parse task changed before metadata publication")
    return updated


def _merged_stored(stored: object, incoming: dict[str, Any], mode: str) -> dict[str, Any]:
    current = _current_user_fields(stored)
    internal = {key: value for key, value in stored.items() if key.startswith("_")}
    if set(internal) - {"_generated", "_provenance"}:
        raise _invalid("stored metadata is invalid")
    if "_generated" in internal:
        internal["_generated"] = validate_metadata(internal["_generated"])
    if "_provenance" in internal:
        raw = internal["_provenance"]
        if not isinstance(raw, dict) or len(raw) > MAX_FIELDS or any(not isinstance(key, str) or not _KEY.fullmatch(key) or not isinstance(value, str) or len(value) > 128 for key, value in raw.items()):
            raise _invalid("stored metadata is invalid")
    edited = merge_metadata(current, incoming, mode=mode)
    if "_generated" in internal:
        validate_metadata({**internal["_generated"], **edited})
    result = {**edited, **internal}
    if len(json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()) > MAX_BYTES:
        raise ValueError("metadata too large")
    return result


def _deadline(started: float) -> None:
    if time.monotonic() - started > DEADLINE_SECONDS:
        raise ServiceError(Kind.UNAVAILABLE, reasons.BUSY, "the metadata operation took too long, try again shortly")


def _check_index(engine: Any, tenant_id: str, dataset_id: str, doc_ids: list[str]) -> None:
    """Refuse before anything is saved when the index is unavailable or the change is too large."""
    condition = {"doc_id": doc_ids, "must_not": {"removed_kwd": "Y"}}
    if engine.search([], [], condition, [], None, 0, 0, index_name(tenant_id), [dataset_id]).total > MAX_INDEX_ROWS:
        raise ServiceError(Kind.CONFLICT, reasons.FIELDS_INVALID, "too many indexed chunks for this metadata operation")


def write_index_metadata(engine: Any, tenant_id: str, dataset_id: str, document_id: str, stored: dict[str, Any]) -> bool:
    """Copy one document's saved metadata to all its chunks; False when some chunk was not updated."""
    encoded = json.dumps(stored, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return bool(engine.update({"doc_id": [document_id]}, {INDEX_FIELD: encoded}, index_name(tenant_id), dataset_id))


def _copy_to_index(engine: Any, tenant_id: str, dataset_id: str, changed: dict[str, dict[str, Any]], started: float) -> bool:
    """Copy saved metadata to the index. What is not copied keeps its note, and the worker finishes it (R-273)."""
    for document_id, stored in changed.items():
        if time.monotonic() - started > DEADLINE_SECONDS:
            return False
        try:
            if not write_index_metadata(engine, tenant_id, dataset_id, document_id, stored):
                return False
        except DocStoreError as exc:
            logger.warning("metadata saved, index copy pending dataset=%s error=%s", dataset_id, type(exc).__name__)
            return False
        with DB.connection_context():
            index_sync_markers.clear_documents([document_id])
    return True


def batch_edit_metadata(
    settings: Settings,
    principal: Principal,
    dataset_id: str,
    document_ids: object,
    metadata: object,
    mode: str,
    *,
    doc_store: Any = None,
) -> dict[str, Any]:
    ids = _ids(document_ids, MAX_DOCUMENTS)
    if mode not in {"merge", "replace"}:
        raise _invalid()
    try:
        incoming = validate_metadata(metadata)
    except ValueError:
        raise _invalid("the metadata fields are not valid") from None
    authorize_upload(principal, dataset_id)
    started = time.monotonic()
    with _named_lock(upload_lock_name(dataset_id), 10, "another change to this dataset is running, try again shortly"):
        visible = authorize_upload(principal, dataset_id)
        with DB.connection_context():
            documents = list(Document.select(Document.id, Document.kb_id, Document.run, Document.meta_fields, Document.created_by).where((Document.kb_id == dataset_id) & Document.id.in_(ids)))
        if len(documents) != len(ids):
            raise ServiceError(Kind.NOT_FOUND, reasons.DATASET_NOT_FOUND, "not found")
        # The same per-document right as a single-document change, judged on the permission subject (D-09, D-26).
        # One refused document refuses the whole batch before anything is read or written.
        for document in documents:
            if not can_remove_document(document.created_by, visible.dataset.created_by, principal.user_id, visible.scope.subject):
                raise ServiceError(Kind.FORBIDDEN, reasons.FORBIDDEN, "forbidden")
        if any(document.run == "1" for document in documents):
            raise ServiceError(Kind.CONFLICT, reasons.PARSE_RUNNING, "wait for parsing to finish before editing metadata")
        with DB.connection_context():
            require_no_running_job(dataset_id, "wait for the dataset job to finish before editing metadata")
        changed = {}
        try:
            for document in documents:
                changed[document.id] = _merged_stored(document.meta_fields or {}, incoming, mode)
        except ValueError:
            raise _invalid("stored metadata is invalid") from None
        engine = doc_store if doc_store is not None else get_doc_store(settings)
        try:
            _check_index(engine, visible.scope.tenant_id, dataset_id, ids)
        except DocStoreError:
            raise _unavailable() from None
        with DB.connection_context(), DB.atomic():
            current = list(Document.select(Document.id, Document.run).where((Document.kb_id == dataset_id) & Document.id.in_(ids)))
            if len(current) != len(ids):
                raise ServiceError(Kind.NOT_FOUND, reasons.DATASET_NOT_FOUND, "not found")
            if any(doc.run == "1" for doc in current):
                raise ServiceError(Kind.CONFLICT, reasons.PARSE_RUNNING, "a selected document changed while metadata was saved")
            stamp = current_timestamp_ms()
            for doc_id in ids:
                if Document.update(meta_fields=changed[doc_id], update_time=stamp, update_date=timestamp_to_date(stamp)).where((Document.id == doc_id) & (Document.kb_id == dataset_id)).execute() != 1:
                    raise ServiceError(Kind.CONFLICT, reasons.FIELDS_INVALID, "a selected document changed while metadata was saved")
            index_sync_markers.mark_documents(dataset_id, ids)
        copied = _copy_to_index(engine, visible.scope.tenant_id, dataset_id, changed, started)
    load_visible_dataset(principal, dataset_id)
    return {"document_ids": ids, "count": len(ids), **({} if copied else {"index_pending": True})}


def get_flattened_metadata(principal: Principal, dataset_ids: object, *, page: int = 1) -> dict[str, Any]:
    if type(page) is not int or not 1 <= page <= 100:
        raise _invalid()
    ids = _ids(dataset_ids, MAX_DATASETS)
    visible = [load_visible_dataset(principal, dataset_id) for dataset_id in ids]
    rows = []
    bytes_seen = 0
    started = time.monotonic()
    with DB.connection_context():
        for dataset in visible:
            query = Document.select(Document.meta_fields).where(Document.kb_id == dataset.dataset.id).limit(MAX_INDEX_ROWS - len(rows) + 1)
            try:
                for row in query.iterator():
                    if len(rows) >= MAX_INDEX_ROWS:
                        raise ServiceError(Kind.CONFLICT, reasons.FIELDS_INVALID, "too many documents for this metadata view")
                    if len(rows) % 64 == 0:
                        _deadline(started)
                    fields = effective_metadata(row.meta_fields or {})
                    bytes_seen += len(json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode())
                    if bytes_seen > MAX_AGGREGATE_BYTES:
                        raise ServiceError(Kind.CONFLICT, reasons.FIELDS_INVALID, "too much metadata for this view")
                    rows.append(fields)
            except (ValueError, TypeError, AttributeError):
                raise _invalid("stored metadata is invalid") from None
    try:
        fields = flatten_metadata(rows, page=page)
    except ValueError:
        raise _invalid("stored metadata is invalid") from None
    for dataset_id in ids:
        load_visible_dataset(principal, dataset_id)
    return {"fields": fields, "page": page, "page_size": VALUE_PAGE_SIZE, "has_more": any(field["total"] > page * VALUE_PAGE_SIZE for field in fields)}


def get_metadata_config(principal: Principal, dataset_id: str) -> dict[str, Any]:
    visible = load_visible_dataset(principal, dataset_id)
    try:
        config = ParserConfig.model_validate(visible.dataset.parser_config)
    except ValidationError:
        raise _invalid("stored metadata configuration is invalid") from None
    return {
        "enabled": config.auto_metadata,
        "schema": [field.model_dump() for field in config.metadata_schema],
        "model_id": config.metadata_model_id,
    }
