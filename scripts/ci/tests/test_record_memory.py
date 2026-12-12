import pytest

from scripts import record_memory
from scripts.record_memory import check_budget

pytestmark = pytest.mark.unit


def test_phase4_preserves_core_budget_with_later_profiles_enabled():
    rows = [
        {"service": "es01", "limit_mib": 2048, "used_mib": 1600},
        {"service": "app", "limit_mib": 768, "used_mib": 400},
        {"service": "tei", "limit_mib": 3072, "used_mib": 2200},
        {"service": "deepdoc", "limit_mib": 3072, "used_mib": 600},
    ]

    assert check_budget(rows, phase4=True) == (2000, [])
    assert check_budget(rows) == (4800, ["total exceeds budget"])


def test_phase4_enforces_core_total_and_each_later_profile_limit():
    rows = [
        {"service": "es01", "limit_mib": 2048, "used_mib": 1900},
        {"service": "app", "limit_mib": 2048, "used_mib": 2000},
        {"service": "tei", "limit_mib": 3072, "used_mib": 3073},
        {"service": "deepdoc", "limit_mib": 4096, "used_mib": 600},
    ]

    assert check_budget(rows, phase4=True) == (
        3900,
        [
            "tei exceeds its limit",
            "deepdoc needs a container limit of at most 3072 MiB",
            "Phase 4 services exceed budget",
        ],
    )


def test_record_preserves_decisions_after_the_memory_report(tmp_path, monkeypatch):
    decisions = tmp_path / "DECISIONS.md"
    remaining_decisions = "| R-179 | Cancel totals | Recorded decision |\n\n## Next section\nKeep this too.\n"
    decisions.write_text(f"# Decisions\n\n{record_memory.HEADING}\n\nOld sample.\n" + remaining_decisions)
    monkeypatch.setattr(record_memory, "DECISIONS", decisions)

    record_memory.record("New sample.")

    assert decisions.read_text() == f"# Decisions\n\n{record_memory.HEADING}\n\nNew sample.\n\n" + remaining_decisions
