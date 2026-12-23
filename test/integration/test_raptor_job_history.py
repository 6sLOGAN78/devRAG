"""Deleting the RAPTOR index revokes the running and done generations and keeps failed and cancelled outcomes (audit R3 WR-03).

``done`` is revoked on purpose: visible_summaries and read_artifact accept only a ``done`` job, so the revocation hides the
old generation even when the index delete fails (fail closed).

Runs on a scratch MySQL database with the real migrations; the index and storage are in-memory fakes, so no shared tenant
data is read or written.
"""
from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from api.db.database import DB, init_database
from api.db.migrations.runner import run_migrations
from api.db.models import DatasetJob
from api.db.services import dataset_artifact_service as artifacts
from api.db.services import dataset_job_service as jobs
from test.helpers.db import app_connection_settings, scratch_database

pytestmark = pytest.mark.integration

TENANT = "e" * 32
DATASET = "d" * 32
USER = "c" * 32
STALE_TIME = 1_000


@pytest.fixture(scope="module")
def scratch() -> Iterator[None]:
    with scratch_database() as name:
        database = init_database(app_connection_settings(name))
        try:
            run_migrations()
            yield
        finally:
            database.close_all()
            DB.initialize(None)


class Index:
    def delete(self, condition, _index, _dataset):
        assert condition == {"origin_kwd": "raptor"}
        return 0


def _job(job_id: str, status: str) -> None:
    DatasetJob.create(id=job_id, tenant_id=TENANT, kb_id=DATASET, created_by=USER, job_type="raptor", status=status,
                      digest="f" * 64, generation=job_id)
    # BaseModel stamps rows on save; set an old time afterwards so a later rewrite is visible.
    DatasetJob.update(create_time=STALE_TIME, update_time=STALE_TIME).where(DatasetJob.id == job_id).execute()


def test_running_and_done_generations_are_revoked_failed_and_cancelled_are_kept(scratch, monkeypatch):
    visible = SimpleNamespace(scope=SimpleNamespace(tenant_id=TENANT))
    monkeypatch.setattr(jobs, "_owned", lambda *_a: visible)
    statuses = {"1" * 32: "done", "2" * 32: "failed", "3" * 32: "cancelled", "4" * 32: "running"}
    with DB.connection_context():
        for job_id, status in statuses.items():
            _job(job_id, status)
    principal = SimpleNamespace(user_id=USER)
    result = artifacts.delete_derived_index(None, principal, DATASET, "raptor", doc_store=Index(), storage=SimpleNamespace(delete=lambda *_a: None))
    assert result["deleted_count"] == 0
    with DB.connection_context():
        after = {row.id: row for row in DatasetJob.select().where(DatasetJob.kb_id == DATASET)}
    assert {job_id: row.status for job_id, row in after.items()} == {**statuses, "1" * 32: "cancelled", "4" * 32: "cancelled"}
    assert all(int(after[job_id].update_time) > STALE_TIME for job_id in ("1" * 32, "4" * 32)), "the revocation is stamped"
    assert all(int(after[job_id].update_time) == STALE_TIME for job_id in ("2" * 32, "3" * 32)), "failed and cancelled runs keep their time"
