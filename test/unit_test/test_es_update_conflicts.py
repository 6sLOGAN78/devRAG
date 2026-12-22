"""An update that skipped rows is not a success (audit R3 WR-01).

``update_by_query`` runs with ``conflicts="proceed"``: a row changed by a concurrent writer is counted in
``version_conflicts`` and skipped, not reported in ``failures``. Callers rely on ``False`` to refuse the change.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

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
