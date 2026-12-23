"""Dataset job and derived-index management is judged on the permission subject, never an inherited role (D-09, D-26).

Audit R3 CR-02: an API token resolves to its owner's ``owner`` role, so deciding on ``scope.role`` elevated every token over
every team dataset of the workspace. These tests fail on the first service call, before any database, queue or index use.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.db.services import dataset_artifact_service as artifacts
from api.db.services import dataset_job_service as jobs
from api.db.services.auth_service import AUTH_API, AUTH_JWT, Principal
from api.db.services.knowledgebase_service import VisibleDataset
from api.db.services.service_errors import Kind, ServiceError
from api.db.services.tenant_scope import ActingScope

pytestmark = pytest.mark.unit

TENANT = "t" * 32
OWNER = "o" * 32
MEMBER = "m" * 32
DATASET = "d" * 32
JOB = "a" * 32


class Untouchable:
    """Any queue, index or storage use means authorization was skipped."""

    def __getattr__(self, name):
        pytest.fail(f"{name} reached before the caller was authorized")


def _visible(monkeypatch, *, role: str, subject: str, created_by: str = MEMBER) -> None:
    dataset = SimpleNamespace(id=DATASET, created_by=created_by, parser_config={"raptor": True}, embd_id="e")
    scope = ActingScope(TENANT, role, subject)
    monkeypatch.setattr(jobs, "load_visible_dataset", lambda *_a: VisibleDataset(dataset, scope))


def _token() -> Principal:
    return Principal(OWNER, TENANT, "owner", AUTH_API, False)


@pytest.mark.parametrize("call", [
    lambda: jobs.start_job(None, _token(), DATASET, "raptor", queue=Untouchable()),
    lambda: jobs.start_job(None, _token(), DATASET, "enrich", queue=Untouchable()),
    lambda: jobs.cancel_job(_token(), DATASET, JOB),
    lambda: artifacts.delete_derived_index(None, _token(), DATASET, "raptor", doc_store=Untouchable(), storage=Untouchable()),
], ids=["start-raptor", "start-enrich", "cancel", "delete-raptor"])
def test_an_api_token_is_not_elevated_over_a_members_team_dataset(monkeypatch, call):
    _visible(monkeypatch, role="owner", subject="api_token")
    with pytest.raises(ServiceError) as error:
        call()
    assert error.value.kind is Kind.FORBIDDEN


def test_a_token_still_manages_what_its_user_created(monkeypatch):
    _visible(monkeypatch, role="owner", subject="api_token", created_by=OWNER)
    assert jobs._owned(_token(), DATASET).dataset.created_by == OWNER


@pytest.mark.parametrize("subject", ["owner", "admin"])
def test_an_elevated_session_manages_a_members_team_dataset(monkeypatch, subject):
    _visible(monkeypatch, role=subject, subject=subject)
    assert jobs._owned(Principal(OWNER, TENANT, subject, AUTH_JWT, False), DATASET).scope.subject == subject


@pytest.mark.parametrize("subject", ["normal", "beta_token"])
def test_a_normal_member_or_beta_token_cannot_manage_another_members_dataset(monkeypatch, subject):
    _visible(monkeypatch, role="owner", subject=subject)
    with pytest.raises(ServiceError) as error:
        jobs._owned(Principal(OWNER, TENANT, "owner", AUTH_JWT, False), DATASET)
    assert error.value.kind is Kind.FORBIDDEN
