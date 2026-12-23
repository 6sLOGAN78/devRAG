"""An update that skipped rows is not a success (audit R3 WR-01).

``update_by_query`` runs with ``conflicts="proceed"``: a row changed by a concurrent writer is counted in
``version_conflicts`` and skipped, not reported in ``failures``. Callers rely on ``False`` to refuse the change.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from common.doc_store.doc_store_base import DocStoreError
from rag.utils.es_conn import ESConnection
from test.helpers.app import memory_settings

pytestmark = pytest.mark.unit


def _connection(body: dict) -> ESConnection:
    conn = ESConnection(memory_settings())
    conn._client = SimpleNamespace(update_by_query=lambda **_kw: SimpleNamespace(body=body))
    return conn


def _update(body: dict) -> bool:
    return _connection(body).update({"id": ["a" * 32 + "_0"]}, {"available_int": 0}, "ragflow_" + "e" * 32, "d" * 32)


def test_a_clean_update_succeeds():
    assert _update({"total": 1, "updated": 1, "version_conflicts": 0, "failures": []}) is True


def test_skipped_version_conflicts_are_a_failure():
    assert _update({"total": 2, "updated": 1, "version_conflicts": 1, "failures": []}) is False


def test_reported_failures_are_a_failure():
    assert _update({"total": 1, "updated": 0, "version_conflicts": 0, "failures": [{"cause": {"type": "x"}}]}) is False


def test_a_zero_match_update_keeps_its_meaning():
    # Unchanged: callers that need a match check it themselves (for example by reading the row back).
    assert _update({"total": 0, "updated": 0, "version_conflicts": 0, "failures": []}) is True


# --- delete and delete_idx: a partial delete raises (it used to report the partial count as complete) ------------------


def _deleting(body: dict) -> ESConnection:
    conn = ESConnection(memory_settings())
    conn._client = SimpleNamespace(delete_by_query=lambda **_kw: SimpleNamespace(body=body))
    return conn


def _delete(body: dict) -> int:
    return _deleting(body).delete({"origin_kwd": "raptor"}, "ragflow_" + "e" * 32, "d" * 32)


def test_a_complete_delete_returns_its_count():
    assert _delete({"total": 3, "deleted": 3, "version_conflicts": 0, "failures": [], "timed_out": False}) == 3


@pytest.mark.parametrize("partial", [
    {"total": 3, "deleted": 2, "version_conflicts": 1, "failures": [], "timed_out": False},
    {"total": 3, "deleted": 2, "version_conflicts": 0, "failures": [{"cause": {"type": "x"}}], "timed_out": False},
    {"total": 3, "deleted": 1, "version_conflicts": 0, "failures": [], "timed_out": True},
], ids=["version-conflicts", "failures", "timed-out"])
def test_a_partial_delete_raises(partial):
    with pytest.raises(DocStoreError):
        _delete(partial)
    with pytest.raises(DocStoreError):
        _deleting(partial).delete_idx("ragflow_" + "e" * 32, "d" * 32)


def test_a_complete_dataset_row_delete_returns():
    assert _deleting({"total": 1, "deleted": 1, "version_conflicts": 0, "failures": [], "timed_out": False}).delete_idx("ragflow_" + "e" * 32, "d" * 32) is None


def test_an_update_that_timed_out_is_a_failure():
    assert _update({"total": 2, "updated": 1, "version_conflicts": 0, "failures": [], "timed_out": True}) is False
