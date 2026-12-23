"""Deleting the RAPTOR index revokes the published generation even when the index delete fails (fail closed).

``delete_derived_index`` cancels the running and done RAPTOR jobs before it deletes summary rows. ``visible_summaries``
and ``read_artifact`` accept only a ``done`` job, so after a raised or partial index delete the old generation's
summaries and artifact are no longer served. A failed or already cancelled run is left with its recorded outcome.

The relational side runs on a temporary SQLite file with the real Peewee models (no services needed); the index
and object store are in-memory fakes.
"""
from __future__ import annotations

import hashlib
from contextlib import nullcontext
from types import SimpleNamespace

import peewee
import pytest

from api.db.database import DB
from api.db.models import DatasetAlteration, DatasetJob, Document, DocumentAsset, Task
from api.db.services import dataset_artifact_service as artifacts
from api.db.services import dataset_job_service as jobs
from api.db.services.auth_service import AUTH_JWT, Principal
from api.db.services.knowledgebase_service import VisibleDataset
from api.db.services.raptor_visibility import visible_summaries
from api.db.services.service_errors import Kind, ServiceError
from api.db.services.tenant_scope import ActingScope
from common.doc_store.doc_store_base import DocStoreError, SearchResult

pytestmark = pytest.mark.unit

TENANT = "e" * 32
DATASET = "d" * 32
USER = "c" * 32
D1, D2 = "1" * 32, "2" * 32
T1, T2 = "5" * 32, "6" * 32
DONE, FAILED, CANCELLED = "a" * 32, "b" * 32, "f" * 32
DIGEST = "9" * 64
LEAVES = [f"{D1}_0", f"{D2}_0"]
SUMMARY = {"id": "raptor_" + "7" * 32, "doc_id": D1, "kb_id": DATASET, "origin_kwd": "raptor", "raptor_job_id_kwd": DONE,
           "raptor_generation_kwd": DIGEST, "raptor_level_int": 1, "raptor_leaf_ids_kwd": LEAVES}
ARTIFACT = b'{"schema_version":1}'
ASSET_ID = "8" * 32
PRINCIPAL = Principal(USER, TENANT, "owner", AUTH_JWT, False)
VISIBLE = VisibleDataset(SimpleNamespace(id=DATASET, created_by=USER), ActingScope(TENANT, "owner", "owner"))


class Index:
    """Leaf rows plus one summary row; ``delete`` raises or removes nothing, as configured."""

    def __init__(self, delete_raises: bool):
        self.delete_raises = delete_raises
        self.rows = {leaf: {"id": leaf, "doc_id": leaf[:32], "kb_id": DATASET, "origin_kwd": "", "available_int": 1,
                            "doc_enabled_int": 1, "content_with_weight": f"text of {leaf}", "docnm_kwd": "a.txt"} for leaf in LEAVES}
        self.rows[SUMMARY["id"]] = dict(SUMMARY)

    def search(self, _fields, _hl, condition, *_rest):
        hits = [dict(self.rows[i]) for i in condition.get("id", []) if i in self.rows]
        return SearchResult(total=len(hits), hits=hits, aggregations={})

    def delete(self, condition, _index, _dataset):
        assert condition == {"origin_kwd": "raptor"}
        if self.delete_raises:
            raise DocStoreError("delete failed")
        return 0  # partial: the summary row is left behind


class Blobs:
    def __init__(self):
        self.objects = {"tenant/raptor.json": ARTIFACT}

    def size(self, _bucket, key):
        return len(self.objects[key])

    def get(self, _bucket, key):
        return self.objects[key]

    def rm(self, _bucket, key):
        self.objects.pop(key, None)


@pytest.fixture
def world(monkeypatch, tmp_path):
    previous = DB.obj
    db = peewee.SqliteDatabase(str(tmp_path / "jobs.sqlite"))  # a file: connection_context() reopens the connection
    DB.initialize(db)
    models = [Document, Task, DatasetJob, DocumentAsset, DatasetAlteration]
    db.create_tables(models)
    snapshot = []
    for doc, task in ((D1, T1), (D2, T2)):
        Document.create(id=doc, kb_id=DATASET, parser_id="naive", type="doc", created_by=USER, suffix="txt",
                        content_hash="h", run="3", status="1")
        Task.create(id=task, doc_id=doc, task_type="parse", progress=1)
        snapshot.append({"id": doc, "hash": "h", "source_tasks": [task]})
    for job_id, status in ((DONE, "done"), (FAILED, "failed"), (CANCELLED, "cancelled")):
        DatasetJob.create(id=job_id, tenant_id=TENANT, kb_id=DATASET, created_by=USER, job_type="raptor", status=status,
                          digest=DIGEST, generation=job_id, snapshot=snapshot, total=1)
    DocumentAsset.create(id=ASSET_ID, tenant_id=TENANT, kb_id=DATASET, doc_id=None, kind="raptor", object_key="tenant/raptor.json",
                         mime_type="application/json", size=len(ARTIFACT), sha256=hashlib.sha256(ARTIFACT).hexdigest(),
                         generation_id=DONE, width=0, height=0, source_manifest=LEAVES)
    monkeypatch.setattr(jobs, "_owned", lambda *_a: VISIBLE)
    monkeypatch.setattr(artifacts.datasets, "load_visible_dataset", lambda *_a: VISIBLE)
    monkeypatch.setattr(artifacts.datasets, "_named_lock", lambda *_a: nullcontext())
    try:
        yield
    finally:
        db.close()
        DB.initialize(previous)


def _served(index: Index, blobs: Blobs) -> tuple[bool, bool]:
    summaries = visible_summaries([dict(SUMMARY)], index, TENANT, [DATASET])
    try:
        artifacts.read_artifact(None, PRINCIPAL, f"{ASSET_ID}.json", doc_store=index, storage=blobs)
        artifact = True
    except ServiceError as error:
        assert error.kind is Kind.NOT_FOUND
        artifact = False
    return SUMMARY["id"] in summaries, artifact


def _statuses() -> dict[str, str]:
    with DB.connection_context():
        return {job.id: job.status for job in DatasetJob.select()}


def test_a_raised_index_delete_still_revokes_the_old_generation(world):
    index, blobs = Index(delete_raises=True), Blobs()
    assert _served(index, blobs) == (True, True), "the fixture must serve the generation before deletion"
    with pytest.raises(ServiceError) as error:
        artifacts.delete_derived_index(None, PRINCIPAL, DATASET, "raptor", doc_store=index, storage=blobs)
    assert error.value.kind is Kind.UNAVAILABLE
    assert SUMMARY["id"] in index.rows, "the summary row is still in the index"
    assert _served(index, blobs) == (False, False)
    assert _statuses() == {DONE: "cancelled", FAILED: "failed", CANCELLED: "cancelled"}


def test_rows_left_behind_by_a_partial_delete_are_not_served(world):
    index, blobs = Index(delete_raises=False), Blobs()
    assert _served(index, blobs) == (True, True)
    result = artifacts.delete_derived_index(None, PRINCIPAL, DATASET, "raptor", doc_store=index, storage=blobs)
    assert result["deleted_count"] == 0 and SUMMARY["id"] in index.rows
    assert _served(index, blobs) == (False, False)
    assert _statuses() == {DONE: "cancelled", FAILED: "failed", CANCELLED: "cancelled"}
