"""Small audit findings: R2 IN-01 to IN-03, R3 IN-01 and IN-02."""
from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace



import pytest

from rag.llm.errors import ModelException
from rag.parsers.backends import mistral, paddleocr
from rag.parsers.types import ParseReport, SourceFile
from test.helpers.office_files import make_docx

pytestmark = pytest.mark.unit


def test_docx_images_resolve_against_the_packages_own_main_part(tmp_path, monkeypatch):
    from rag.parsers import docx

    renamed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(make_docx(["Harbor"]))) as old, zipfile.ZipFile(renamed, "w") as new:
        for item in old.infolist():
            name = item.filename.replace("word/document.xml", "word/main.xml").replace("_rels/document.xml.rels", "_rels/main.xml.rels")
            new.writestr(name, old.read(item).replace(b"word/document.xml", b"word/main.xml"))
    path = tmp_path / "renamed.docx"
    path.write_bytes(renamed.getvalue())
    parts = []

    class Images:
        enabled = True

        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return None

        def for_element(self, _element, part):
            parts.append(part)
            return ()

    monkeypatch.setattr(docx, "OOXMLImages", Images)
    list(docx.parse(SourceFile(path, "docx", path.stat().st_size), ParseReport()))
    assert parts and set(parts) == {"/word/main.xml"}


def test_mistral_refuses_an_answer_that_leaves_pages_out():
    page = {"index": 0, "markdown": "Harbor"}
    with pytest.raises(ModelException):
        mistral.normalize({"pages": [page]}, {1: (100.0, 100.0), 2: (100.0, 100.0)}, {1, 2})
    assert mistral.normalize({"pages": [page]}, {1: (100.0, 100.0)}, {1}).blocks


def test_paddleocr_job_ids_must_match_whole():
    assert paddleocr._JOB_ID.fullmatch("job-1") and not paddleocr._JOB_ID.fullmatch("job-1\n")


def test_starting_a_job_reconciles_only_its_own_dataset(monkeypatch):
    from api.db.services import dataset_job_service as jobs

    seen = []

    class Reached(Exception):
        pass

    def reconcile(*args, **kwargs):
        seen.append((args, kwargs))
        raise Reached

    visible = SimpleNamespace(dataset=SimpleNamespace(parser_config={}, embd_id="e"), scope=SimpleNamespace(tenant_id="t" * 32))
    monkeypatch.setattr(jobs, "_owned", lambda *_a: visible)
    monkeypatch.setattr(jobs, "_config", lambda *_a: {})
    monkeypatch.setattr(jobs, "reconcile_running_jobs", reconcile)
    with pytest.raises(Reached):
        jobs.start_job(None, None, "d" * 32, jobs.JOB_TYPE, queue=SimpleNamespace(ping=lambda: None))
    assert seen == [((), {"dataset_id": "d" * 32})]


def test_adding_a_capability_without_its_legacy_row_is_a_conflict(monkeypatch):
    from api.db.services import tenant_model_service as models
    from api.db.services.service_errors import Kind, ServiceError

    monkeypatch.setattr(models.TenantModel, "get_or_none", classmethod(lambda cls, *_a: SimpleNamespace(id="m", instance_id="i", model_type=1)))
    monkeypatch.setattr(models.TenantModel, "update", classmethod(lambda cls, **_k: pytest.fail("changed before the check")))
    monkeypatch.setattr(models.TenantLLM, "get_or_none", classmethod(lambda cls, *_a: None))
    with pytest.raises(ServiceError) as error:
        models._insert_model("t", "OpenAI", "p", "i", SimpleNamespace(name="m", model_type="chat"), "e", None)
    assert error.value.kind is Kind.CONFLICT
