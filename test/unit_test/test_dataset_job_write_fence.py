"""Index-wide user writes wait for a running dataset job (audit R3 WR-01).

An enrichment or RAPTOR job rewrites the same chunk rows without the dataset lock. A metadata edit, tag deletion or
PageRank change made meanwhile would race it (lost updates, or a deleted tag written back), so each is refused with
409 ``already_running`` before the index is touched, the same answer as starting a second job.
"""
from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from api.db.models import DatasetJob, Document, Knowledgebase
from api.db.services import dataset_tag_service as tags
from api.db.services import document_metadata_service as metadata
from api.db.services import knowledgebase_service as datasets
from api.db.services.auth_service import AUTH_JWT, Principal
from api.db.services.knowledgebase_service import VisibleDataset
from api.db.services.service_errors import Kind, ServiceError
from api.db.services.tenant_scope import ActingScope

pytestmark = pytest.mark.unit

TENANT = "e" * 32
DATASET = "d" * 32
USER = "c" * 32
DOC = "1" * 32
VISIBLE = VisibleDataset(SimpleNamespace(id=DATASET, created_by=USER, pagerank=0, parser_id="naive"), ActingScope(TENANT, "owner", "owner"))
PRINCIPAL = Principal(USER, TENANT, "owner", AUTH_JWT, False)


class Untouchable:
    def __getattr__(self, name):
        pytest.fail(f"index {name} reached while a dataset job is running")


class Rows(list):
    """A fake peewee query: iterable rows, ``exists()`` and ``first()``."""

    def where(self, *_a):
        return self

    def exists(self):
        return bool(self)

    def first(self):
        return self[0] if self else None


class Idle(Rows):
    """Documents of the dataset, none of them parsing (the ``run == "1"`` existence probe answers no)."""

    def exists(self):
        return False


@pytest.fixture
def job_running(monkeypatch):
    db = SimpleNamespace(connection_context=nullcontext, atomic=nullcontext)
    for module in (metadata, tags, datasets):
        monkeypatch.setattr(module, "DB", db)
        monkeypatch.setattr(module, "_named_lock", lambda *_a: nullcontext())
    # No document is parsing; one dataset job is running.
    monkeypatch.setattr(Document, "select", classmethod(lambda cls, *_f: Idle(
        [SimpleNamespace(id=DOC, kb_id=DATASET, run="3", meta_fields={}, created_by=USER)])))
    monkeypatch.setattr(DatasetJob, "select", classmethod(lambda cls, *_f: Rows([SimpleNamespace(id="a" * 32)])))


def _conflict(call) -> None:
    with pytest.raises(ServiceError) as error:
        call()
    assert error.value.kind is Kind.CONFLICT and error.value.reason == "already_running"


def test_metadata_edit_waits_for_a_running_job(monkeypatch, job_running):
    monkeypatch.setattr(metadata, "authorize_upload", lambda *_a: VISIBLE)
    monkeypatch.setattr(metadata, "load_visible_dataset", lambda *_a: VISIBLE)
    _conflict(lambda: metadata.batch_edit_metadata(None, PRINCIPAL, DATASET, [DOC], {"reviewed": True}, "merge", doc_store=Untouchable()))


def test_tag_deletion_waits_for_a_running_job(monkeypatch, job_running):
    monkeypatch.setattr(tags, "load_visible_dataset", lambda *_a: VISIBLE)
    monkeypatch.setattr(tags, "_require_manage", lambda *_a: None)
    _conflict(lambda: tags.delete_tags(None, PRINCIPAL, DATASET, ["lighthouse"], doc_store=Untouchable()))


def test_pagerank_change_waits_for_a_running_job(monkeypatch, job_running):
    monkeypatch.setattr(datasets, "_require_manage", lambda *_a: None)
    monkeypatch.setattr(datasets, "_validated_changes", lambda *_a: SimpleNamespace())
    monkeypatch.setattr(Knowledgebase, "get_or_none", classmethod(lambda cls, *_a: SimpleNamespace(doc_num=1, chunk_num=1)))
    _conflict(lambda: datasets.update_dataset(None, VISIBLE, USER, {"pagerank": 10}, doc_store=Untouchable()))
