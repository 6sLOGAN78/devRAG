"""A metadata batch edit needs the same per-document modify right as a single-document action (D-09, D-26).

Audit R3 CR-01: the batch only checked the dataset-level upload permission, so any member could overwrite another
member's document metadata. The whole batch is refused if one selected document fails, before the index is touched.
"""
from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from api.db.models import Document
from api.db.services import document_metadata_service as metadata
from api.db.services.auth_service import AUTH_API, AUTH_JWT, Principal
from api.db.services.knowledgebase_service import VisibleDataset
from api.db.services.service_errors import Kind, ServiceError
from api.db.services.tenant_scope import ActingScope

pytestmark = pytest.mark.unit

TENANT = "e" * 32
DATASET = "d" * 32
CREATOR = "c" * 32  # created the team dataset
MEMBER = "b" * 32  # a normal member
OTHER = "a" * 32  # another normal member
MINE, THEIRS = "1" * 32, "2" * 32


class ReachedIndex(Exception):
    """Authorization passed: the batch went on to read the index."""


class Index:
    def search(self, *_args, **_kwargs):
        raise ReachedIndex


class Untouchable:
    def __getattr__(self, name):
        pytest.fail(f"index {name} reached before every selected document was authorized")


@pytest.fixture
def stored(monkeypatch):
    rows = {MINE: MEMBER, THEIRS: OTHER}

    class Query:
        def __init__(self, ids):
            self.ids = ids

        def where(self, *_args):
            return [SimpleNamespace(id=i, kb_id=DATASET, run="3", meta_fields={}, created_by=rows[i]) for i in self.ids]

    state = {"ids": []}
    monkeypatch.setattr(metadata, "DB", SimpleNamespace(connection_context=nullcontext, atomic=nullcontext))
    monkeypatch.setattr(metadata, "_named_lock", lambda *_a: nullcontext())
    monkeypatch.setattr(metadata, "require_no_running_job", lambda *_a: None)  # no dataset job is running
    monkeypatch.setattr(Document, "select", classmethod(lambda cls, *_f: Query(state["ids"])))
    return state


def _as(monkeypatch, subject: str, role: str) -> None:
    visible = VisibleDataset(SimpleNamespace(id=DATASET, created_by=CREATOR), ActingScope(TENANT, role, subject))
    monkeypatch.setattr(metadata, "authorize_upload", lambda *_a: visible)


def _edit(stored, user_id: str, ids: list[str], auth: str = AUTH_JWT, store=None):
    stored["ids"] = ids
    principal = Principal(user_id, TENANT, "owner", auth, False)
    return metadata.batch_edit_metadata(None, principal, DATASET, ids, {"reviewed": True}, "replace", doc_store=store or Untouchable())


def test_a_normal_member_cannot_include_another_members_document(monkeypatch, stored):
    _as(monkeypatch, "normal", "normal")
    with pytest.raises(ServiceError) as error:
        _edit(stored, MEMBER, [MINE, THEIRS])
    assert error.value.kind is Kind.FORBIDDEN


def test_an_api_token_is_not_elevated_to_its_owners_role(monkeypatch, stored):
    _as(monkeypatch, "api_token", "owner")
    with pytest.raises(ServiceError) as error:
        _edit(stored, "8" * 32, [MINE], auth=AUTH_API)
    assert error.value.kind is Kind.FORBIDDEN


def test_a_member_may_edit_their_own_documents(monkeypatch, stored):
    _as(monkeypatch, "normal", "normal")
    with pytest.raises(ReachedIndex):
        _edit(stored, MEMBER, [MINE], store=Index())


@pytest.mark.parametrize("subject,user", [("owner", "8" * 32), ("admin", "9" * 32), ("normal", CREATOR)])
def test_the_dataset_creator_owner_and_admin_may_edit_any_document(monkeypatch, stored, subject, user):
    _as(monkeypatch, subject, subject)
    with pytest.raises(ReachedIndex):
        _edit(stored, user, [MINE, THEIRS], store=Index())
