"""A settings change is saved once and its index copy is finished later when the index fails partway (audit R3 WR-02)."""
# ruff: noqa: F401, F811 -- imported fixtures are discovered by pytest and shadowed by test parameters.
from __future__ import annotations

import json

import pytest

from api.db.database import DB
from api.db.models import Document, SystemSettings
from api.db.services import dataset_tag_service, index_sync_markers, index_sync_service
from api.db.services import document_metadata_service as metadata
from api.db.services import knowledgebase_service as kb
from api.db.services.service_errors import Kind, ServiceError
from common.doc_store.doc_store_base import DocStoreError
from test.integration.test_knowledgebase_service import principal_of
from test.integration.test_phase6_20 import _bound_database, _prepared, fake, indexed, registry, sql, world  # noqa: F401 -- fixture imports

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def private_markers(monkeypatch):
    """The stack's own worker repairs every pending dataset; a name of our own keeps it away from these."""
    monkeypatch.setattr(index_sync_markers, "SOURCE", "index_sync_test")


class FailingAfter:
    """The real store, whose updates start to fail after ``allowed`` of them."""

    def __init__(self, real, allowed: int, *, reads: bool = True) -> None:
        self.real, self.allowed, self.reads = real, allowed, reads

    def update(self, *args, **kwargs):
        if self.allowed <= 0:
            raise DocStoreError("index stopped")
        self.allowed -= 1
        return self.real.update(*args, **kwargs)

    def __getattr__(self, name):
        if not self.reads:
            raise DocStoreError("index stopped")
        return getattr(self.real, name)


def _markers(dataset_id: str) -> int:
    with DB.connection_context():
        return SystemSettings.select().where((SystemSettings.source == index_sync_markers.SOURCE) & (SystemSettings.value == dataset_id)).count()


def _meta(world, doc_id: str) -> list:
    return [json.loads(row[metadata.INDEX_FIELD]) if row.get(metadata.INDEX_FIELD) else {} for row in indexed(world, doc_id=[doc_id])]


def _edit(world, principal, docs, store):
    return metadata.batch_edit_metadata(world.settings, principal, world.dataset.id, list(docs), {"subject": "harbor"}, "merge", doc_store=store)


def test_metadata_saved_while_the_index_fails_is_finished_by_the_worker(world, repo_root):
    docs, principal = _prepared(world, repo_root)
    result = _edit(world, principal, docs, FailingAfter(world.store(), 1))
    assert result == {"document_ids": list(docs), "count": 2, "index_pending": True}
    with DB.connection_context():
        assert all(row.meta_fields == {"subject": "harbor"} for row in Document.select().where(Document.id.in_(docs)))
    copied = [doc for doc in docs if all(value == {"subject": "harbor"} for value in _meta(world, doc))]
    assert len(copied) == 1, "the index stopped after the first document"
    assert _markers(world.dataset.id) == 1, "only the document that was not copied is pending"

    sql("UPDATE `document` SET `run`='1' WHERE `id`=%s", (docs[1],))
    index_sync_service.repair_pending(world.store())
    assert _markers(world.dataset.id) == 1, "a dataset that is parsing is left for a later pass"
    sql("UPDATE `document` SET `run`='3' WHERE `id`=%s", (docs[1],))

    index_sync_service.repair_pending(FailingAfter(world.store(), 0))
    assert _markers(world.dataset.id) == 1, "a failing index keeps the work pending"
    index_sync_service.repair_pending(world.store())
    assert all(value == {"subject": "harbor"} for doc in docs for value in _meta(world, doc))
    assert _markers(world.dataset.id) == 0


def test_metadata_with_the_index_down_changes_nothing(world, repo_root):
    docs, principal = _prepared(world, repo_root)
    with pytest.raises(ServiceError) as refused:
        _edit(world, principal, docs, FailingAfter(world.store(), 0, reads=False))
    assert refused.value.kind is Kind.UNAVAILABLE
    with DB.connection_context():
        assert all(row.meta_fields == {} for row in Document.select().where(Document.id.in_(docs)))
    assert _markers(world.dataset.id) == 0


def test_a_complete_edit_leaves_no_marker(world, repo_root):
    docs, principal = _prepared(world, repo_root)
    assert "index_pending" not in _edit(world, principal, docs, world.store())
    assert _markers(world.dataset.id) == 0 and all(value == {"subject": "harbor"} for doc in docs for value in _meta(world, doc))


def test_pagerank_saved_while_the_index_fails_is_finished_by_the_worker(world, repo_root):
    docs, principal = _prepared(world, repo_root)
    visible = kb.load_visible_dataset(principal, world.dataset.id)
    changed = kb.update_dataset(world.settings, visible, world.owner.user_id, {"pagerank": 7}, doc_store=FailingAfter(world.store(), 0))
    assert changed.pagerank == 7 and _markers(world.dataset.id) == 1
    assert all(row.get("pagerank_fea") != 7 for row in indexed(world, doc_id=list(docs)))
    index_sync_service.repair_pending(world.store())
    assert all(row["pagerank_fea"] == 7 for row in indexed(world, doc_id=list(docs))) and _markers(world.dataset.id) == 0


def test_a_marker_of_a_deleted_document_is_dropped(world, repo_root):
    _prepared(world, repo_root)
    with DB.connection_context():
        index_sync_markers.mark_documents(world.dataset.id, ["f" * 32])
    index_sync_service.repair_pending(world.store())
    assert _markers(world.dataset.id) == 0


def test_a_partial_tag_deletion_reports_what_was_removed(world, repo_root):
    docs, principal = _prepared(world, repo_root)
    store = world.store()
    rows = indexed(world, doc_id=list(docs))
    assert len(rows) >= 2
    for row in rows:
        assert store.update({"id": [row["id"]]}, {"tag_feas": {"harbor": 1.0}, "tags_kwd": ["harbor"]}, kb.index_name(world.owner.tenant_id), world.dataset.id)
    result = dataset_tag_service.delete_tags(world.settings, principal, world.dataset.id, ["harbor"], doc_store=FailingAfter(store, 1))
    assert result == {"deleted": ["harbor"], "count": 1, "complete": False}
    with pytest.raises(ServiceError):
        dataset_tag_service.delete_tags(world.settings, principal, world.dataset.id, ["harbor"], doc_store=FailingAfter(store, 0))
    done = dataset_tag_service.delete_tags(world.settings, principal, world.dataset.id, ["harbor"], doc_store=store)
    assert done == {"deleted": ["harbor"], "count": len(rows) - 1}
