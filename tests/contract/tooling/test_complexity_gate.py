"""The complexity ratchet stays green only while metrics stay at/below baseline."""

from __future__ import annotations

import pytest

from tools.quality import complexity_gate as gate


def test_current_metrics_counts_thresholds() -> None:
    metrics = gate.current_metrics([5, 11, 20, 21, 31, 62])
    assert metrics == {"cc_ge_11": 5, "cc_ge_21": 3, "cc_ge_31": 2, "max_cc": 62}


def test_evaluate_passes_at_baseline_and_fails_above() -> None:
    baseline = {"cc_ge_11": 2, "cc_ge_21": 1, "cc_ge_31": 1, "max_cc": 62}
    ok, detail = gate.evaluate([11, 62], baseline)
    assert ok
    assert detail["max_cc"] == (62, 62)

    ok, detail = gate.evaluate([11, 11, 62], baseline)
    assert not ok
    assert detail["cc_ge_11"] == (3, 2)


def test_evaluate_rejects_empty_records() -> None:
    with pytest.raises(ValueError, match="no complexity records"):
        gate.evaluate([])


def test_real_tree_is_within_baseline() -> None:
    ok, detail = gate.evaluate(gate.collect_complexities())
    assert ok, f"complexity ratchet exceeded baseline: {detail}"


def test_gate_is_wired_into_check_and_ci() -> None:
    from pathlib import Path

    import tools.dev as dev

    assert "complexity" in dev.CHECK_TASKS
    workflow = Path(".github/workflows/tests.yml").read_text()
    assert "python tools/dev.py complexity" in workflow
