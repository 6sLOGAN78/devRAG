"""Durable notes that an index copy of a saved value may be behind MySQL (audit R3 WR-02, R-273).

MySQL holds the truth for document metadata and dataset PageRank; the index holds a copy on every chunk. The note is written in
the same transaction as the new value and removed once the copy is complete, so a failure or a crash in between leaves the note
for the worker (``index_sync_service.repair_pending``). Callers provide the connection scope.
"""
from __future__ import annotations

from dataclasses import dataclass

from api.db.models import SystemSettings, upsert_setting
from api.db.models.base import current_timestamp_ms

SOURCE = "index_sync"
_DOCUMENT = "index_sync.document."
_DATASET = "index_sync.dataset."


@dataclass(frozen=True)
class Pending:
    dataset_id: str
    document_ids: tuple[str, ...]
    pagerank: bool


def mark_documents(dataset_id: str, document_ids: list[str]) -> None:
    for document_id in document_ids:
        upsert_setting(_DOCUMENT + document_id, dataset_id, source=SOURCE)


def mark_pagerank(dataset_id: str) -> None:
    upsert_setting(_DATASET + dataset_id, dataset_id, source=SOURCE)


def clear_documents(document_ids: list[str]) -> None:
    if document_ids:
        SystemSettings.delete().where(SystemSettings.name.in_([_DOCUMENT + document_id for document_id in document_ids])).execute()


def clear_pagerank(dataset_id: str) -> None:
    SystemSettings.delete().where(SystemSettings.name == _DATASET + dataset_id).execute()


def pending(limit: int) -> list[Pending]:
    """The least recently tried notes, grouped by dataset."""
    rows = SystemSettings.select(SystemSettings.name, SystemSettings.value).where(SystemSettings.source == SOURCE).order_by(
        SystemSettings.update_time, SystemSettings.name).limit(limit).tuples()
    documents: dict[str, list[str]] = {}
    ranks: set[str] = set()
    for name, dataset_id in rows:
        found = documents.setdefault(dataset_id, [])
        if name.startswith(_DOCUMENT):
            found.append(name.removeprefix(_DOCUMENT))
        else:
            ranks.add(dataset_id)
    return [Pending(dataset_id, tuple(ids), dataset_id in ranks) for dataset_id, ids in documents.items()]


def postpone(dataset_id: str) -> None:
    """Move a dataset that could not be repaired now behind the others."""
    SystemSettings.update(update_time=current_timestamp_ms()).where((SystemSettings.source == SOURCE) & (SystemSettings.value == dataset_id)).execute()
