"""RAPTOR summary rows do not outlive their sources or their generation (audit R3 CR-03).

Summaries paraphrase every source document of a generation. They must leave the index when any source document is
deleted, when a newer generation is published, and when their own publication fails after the insert. They are never
listed or edited as the chunks of the document they happen to be filed under.
"""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from api.db.services import chunk_service, dataset_artifact_service, document_service
from api.db.services.dataset_job_service import DatasetChild
from api.db.services.knowledgebase_service import VisibleDataset
from api.db.services.service_errors import Kind, ServiceError
from api.db.services.tenant_scope import ActingScope
from common.doc_store.doc_store_base import DocStoreError, SearchResult
from rag.advanced_rag.raptor import Summary
from rag.svr import dataset_jobs
from rag.svr.control import TaskCancelled, TaskControl
from rag.svr.failure import TaskFailure
from rag.utils.storage_base import StorageError

pytestmark = pytest.mark.unit

TENANT = "e" * 32
DATASET = "d" * 32
DOC, OTHER = "1" * 32, "2" * 32
JOB, EARLIER = "a" * 32, "b" * 32
INDEX = f"ragflow_{TENANT}"


class Store:
    """Records writes; ``fail_*`` switches simulate engine failures."""

    def __init__(self, *, insert_failed=(), fail_delete_for=None):
        self.inserted: list[dict] = []
        self.deleted: list[dict] = []
        self.searches: list[dict] = []
        self.insert_failed = list(insert_failed)
        self.fail_delete_for = fail_delete_for

    def search(self, fields, _hl, condition, *_rest):
        self.searches.append(condition)
        hits = [{"id": f"{DOC}_{i}", "doc_id": DOC, "content_with_weight": f"leaf {i}", "q_2_vec": [1.0, float(i)]} for i in range(2)]
        return SearchResult(total=len(hits), hits=hits, aggregations={})

    def insert(self, rows, _index, _dataset):
        self.inserted.extend(rows)
        return self.insert_failed

    def delete(self, condition, _index, _dataset):
        if self.fail_delete_for and self.fail_delete_for in condition:
            raise DocStoreError("delete failed")
        self.deleted.append(condition)
        return 1


@dataclass(frozen=True)
class Ctx:
    doc_name: str = "source.txt"
    embd_id: str = ""
    parser_id: str = ""


CHILD = DatasetChild(JOB, JOB, DOC, DATASET, TENANT, "c" * 64, "f" * 64,
                     {"raptor_model_id": "m", "embedding_model_id": "e"}, "", 0, (DOC, OTHER))
SUMMARY = Summary("raptor_" + "9" * 32, 1, "Both sources agree.", (1.0, 0.0), (f"{DOC}_0", f"{DOC}_1"), (f"{DOC}_0", f"{DOC}_1"))


@pytest.fixture
def raptor(monkeypatch):
    """run_raptor with every model, database and lock dependency replaced; returns a runner and the persist recorder."""
    state = {"persist": None, "current_calls": 0, "cancel_after": None}

    def current(_child, _control):
        state["current_calls"] += 1
        if state["cancel_after"] is not None and state["current_calls"] > state["cancel_after"]:
            raise TaskCancelled("dataset job changed")

    def persist(*_args, **_kwargs):
        if state["persist"] is not None:
            raise state["persist"]
        return "artifact.json"

    monkeypatch.setattr(dataset_jobs, "_current", current)
    monkeypatch.setattr(dataset_jobs, "embedding_dimensions", lambda _t: {"e": 2})
    monkeypatch.setattr(dataset_jobs, "_task_context", lambda _c: Ctx())
    monkeypatch.setattr(dataset_jobs, "DeepDocClient", lambda _s: None)
    monkeypatch.setattr(dataset_jobs, "build_hierarchy", lambda *_a, **_k: [SUMMARY])
    monkeypatch.setattr(dataset_jobs.datasets, "_named_lock", lambda *_a: nullcontext())
    monkeypatch.setattr(dataset_jobs, "_earlier_raptor_jobs", lambda _child: [EARLIER], raising=False)
    monkeypatch.setattr(dataset_jobs, "_dataset_pagerank", lambda _child: 7)
    monkeypatch.setattr(dataset_artifact_service, "persist_raptor_artifact", persist)

    def run(store):
        deps = SimpleNamespace(doc_store=store, settings=SimpleNamespace(deepdoc=None), embedder=SimpleNamespace(forget=lambda _t: None))
        return dataset_jobs.run_raptor(CHILD, TaskControl(), deps)

    return run, state


def _removed_new_rows(store: Store) -> bool:
    return any(cond.get("id") == [SUMMARY.chunk_id] for cond in store.deleted)


def test_a_published_generation_removes_earlier_generations(raptor):
    run, _ = raptor
    store = Store()
    assert run(store).chunk_ids == (SUMMARY.chunk_id,)
    assert [row["pagerank_fea"] for row in store.inserted] == [7], "summaries rank with their dataset (audit R3 IN-03)"
    assert {"origin_kwd": "raptor", "raptor_job_id_kwd": [EARLIER]} in store.deleted
    assert not _removed_new_rows(store)


@pytest.mark.parametrize("error,reason", [(StorageError("down"), "storage_unavailable"), (ValueError("changed"), "file_too_large")])
def test_rows_are_removed_when_publication_fails_after_the_insert(raptor, error, reason):
    run, state = raptor
    state["persist"] = error
    store = Store()
    with pytest.raises(TaskFailure) as failure:
        run(store)
    assert failure.value.code == reason
    assert _removed_new_rows(store)
    assert {"origin_kwd": "raptor", "raptor_job_id_kwd": [EARLIER]} not in store.deleted, "an unpublished run must not remove the current generation"


def test_rows_are_removed_when_a_partial_insert_fails(raptor):
    run, _ = raptor
    store = Store(insert_failed=[SUMMARY.chunk_id])
    with pytest.raises(TaskFailure):
        run(store)
    assert _removed_new_rows(store)


def test_rows_are_removed_when_the_job_is_cancelled_after_the_insert(raptor):
    run, state = raptor
    state["cancel_after"] = 3  # the start, the lock check before insert, then the check after publication
    store = Store()
    with pytest.raises(TaskCancelled):
        run(store)
    assert store.inserted and _removed_new_rows(store)


def test_a_failed_cleanup_of_earlier_generations_fails_the_run(raptor):
    run, _ = raptor
    store = Store(fail_delete_for="raptor_job_id_kwd")
    with pytest.raises(TaskFailure) as failure:
        run(store)
    assert failure.value.code == "index_unavailable"


def _visible() -> VisibleDataset:
    return VisibleDataset(SimpleNamespace(id=DATASET, created_by="c" * 32), ActingScope(TENANT, "owner", "owner"))


def test_the_chunk_list_never_shows_raptor_summaries(monkeypatch):
    monkeypatch.setattr(chunk_service, "_document", lambda _v, doc_id: SimpleNamespace(id=doc_id))
    store = Store()
    chunk_service.list_chunks(None, _visible(), DOC, doc_store=store)
    assert store.searches[-1].get("must_not") == {"origin_kwd": "raptor"}


def test_a_raptor_summary_cannot_be_edited_through_the_document_chunk_route(monkeypatch):
    # Already refused before this audit: a RAPTOR id matches neither chunk id grammar, so the PATCH answers the one 404.
    class NoIndex:
        def __getattr__(self, name):
            pytest.fail(f"index {name} reached for a RAPTOR id")

    with pytest.raises(ServiceError) as error:
        chunk_service.update_chunk(None, _visible(), None, DOC, SUMMARY.chunk_id, available=False, doc_store=NoIndex())
    assert error.value.kind is Kind.NOT_FOUND


def test_deleting_any_source_document_removes_the_datasets_raptor_rows(monkeypatch):
    class Query:
        def where(self, *_a):
            return [SimpleNamespace(id=OTHER, created_by="c" * 32)]

    class Lock:
        def __init__(self, *_a):
            pass

        def acquire(self):
            pass

        def release(self):
            pass

    monkeypatch.setattr(document_service, "DB", SimpleNamespace(connection_context=nullcontext))
    monkeypatch.setattr(document_service.Document, "select", classmethod(lambda cls, *_f: Query()))
    monkeypatch.setattr(document_service, "DatabaseLock", Lock)
    monkeypatch.setattr(document_service, "_remove_rows", lambda *_a: [])
    monkeypatch.setattr(document_service.file_service, "release_blobs", lambda *_a: None)
    store = Store()
    assert document_service.delete_documents(None, _visible(), "c" * 32, [OTHER], storage=object(), doc_store=store) == 1
    assert {"doc_id": [OTHER]} in store.deleted
    assert {"origin_kwd": "raptor"} in store.deleted


def test_a_failed_raptor_cleanup_refuses_the_document_deletion(monkeypatch):
    class Query:
        def where(self, *_a):
            return [SimpleNamespace(id=OTHER, created_by="c" * 32)]

    class Lock:
        def __init__(self, *_a):
            pass

        def acquire(self):
            pass

        def release(self):
            pass

    removed = []
    monkeypatch.setattr(document_service, "DB", SimpleNamespace(connection_context=nullcontext))
    monkeypatch.setattr(document_service.Document, "select", classmethod(lambda cls, *_f: Query()))
    monkeypatch.setattr(document_service, "DatabaseLock", Lock)
    monkeypatch.setattr(document_service, "_remove_rows", lambda *_a: removed.append(True) or [])
    with pytest.raises(ServiceError) as error:
        document_service.delete_documents(None, _visible(), "c" * 32, [OTHER], storage=object(), doc_store=Store(fail_delete_for="origin_kwd"))
    assert error.value.kind is Kind.UNAVAILABLE
    assert not removed, "the database rows were removed although the summaries are still in the index"
