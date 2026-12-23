"""A workspace the operator has not listed cannot start, or finish, a parse on an operator-billed PDF service (R-271)."""

from __future__ import annotations

import dataclasses

import pytest

from api.db.services.service_errors import Kind
from rag.parsers.types import CLOUD_PDF_BACKENDS
from rag.svr.failure import TaskFailure
from test.helpers.ingest import add_document, add_task, begin_run, run_task
from test.helpers.pdf_files import text_pdf
from test.helpers.uploads import sql
from test.integration import test_ingestion_service as ing_base
from test.integration import test_pipeline_failures as pipeline_base

pytestmark = pytest.mark.integration

_bound_database = ing_base._bound_database
storage = ing_base.storage
space = ing_base.space
settings = ing_base.settings
llm = ing_base.llm
fake = pipeline_base.fake
world = pipeline_base.world
registry = ing_base.registry

# Nothing listens here, so a request that passes the gate ends as native_unavailable and never leaves the host.
CLOSED = {"url": "http://127.0.0.1:9", "api_token": "x" * 32}


def _select(doc_id: str, backend: str) -> None:
    sql("UPDATE `document` SET `parser_config` = JSON_SET(`parser_config`, '$.layout_recognize', %s) WHERE `id` = %s", (backend, doc_id))


def _allow(settings, backend: str, tenant_id: str):
    return dataclasses.replace(settings, deepdoc=dataclasses.replace(settings.deepdoc, **CLOSED, **{f"{backend}_tenants": (tenant_id,)}))


@pytest.mark.parametrize("backend", CLOUD_PDF_BACKENDS)
def test_start_is_refused_before_anything_changes(settings, space, storage, backend):
    owner, dataset = space
    paid = ing_base.one_doc(settings, owner, dataset, storage, "paid.pdf", text_pdf([["Lighthouse 52"]]))
    plain = ing_base.one_doc(settings, owner, dataset, storage, "plain.txt")
    _select(paid["id"], backend)
    error = ing_base.refused(lambda: ing_base.start(settings, owner, dataset, [plain["id"], paid["id"]]))
    assert (error.kind, error.reason) == (Kind.CONFLICT, "pdf_backend_not_allowed")
    for doc in (paid, plain):
        assert ing_base.doc_state(doc["id"])[0] == "0" and ing_base.tasks(doc["id"]) == []
    assert ing_base.stream(settings) == []
    allowed = dataclasses.replace(settings, deepdoc=dataclasses.replace(settings.deepdoc, **{f"{backend}_tenants": (owner.tenant_id,)}))
    assert ing_base.start(allowed, owner, dataset, [paid["id"]])[0].task_count == 1


def test_the_setting_does_not_block_files_that_never_reach_the_service(settings, space, storage):
    owner, dataset = space
    doc = ing_base.one_doc(settings, owner, dataset, storage, "note.txt")
    _select(doc["id"], "tcadp")
    assert ing_base.start(settings, owner, dataset, [doc["id"]])[0].task_count == 1


@pytest.mark.parametrize("backend", CLOUD_PDF_BACKENDS)
def test_the_worker_checks_again_so_a_revoked_workspace_sends_nothing(world, backend):
    doc = add_document(world, "queued.pdf", text_pdf([["Lighthouse 52"]]), parser_config={"layout_recognize": backend})
    task = add_task(doc)
    begin_run(doc)
    revoked = _allow(world.settings, backend, "b" * 32)
    with pytest.raises(TaskFailure) as error:
        run_task(world, task, deps=world.deps(settings=revoked))
    assert (error.value.code, error.value.terminal) == ("pdf_backend_not_allowed", True)
    with pytest.raises(TaskFailure) as error:
        run_task(world, task, deps=world.deps(settings=_allow(world.settings, backend, world.owner.tenant_id)))
    assert error.value.code == "native_unavailable"
