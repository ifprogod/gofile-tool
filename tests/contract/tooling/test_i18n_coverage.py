"""The Vietnamese coverage ratchet measures the whole runtime package and cannot regress."""

from __future__ import annotations

import json

from tools.quality import check_i18n_coverage as gate


def test_baseline_is_the_measured_coverage():
    report = gate.measure()
    for kind in ("static", "templated"):
        assert report[kind]["total"] > 0
        assert report[kind]["coverage"] >= gate.BASELINE[kind]
        assert report[kind]["missing"] == []


def test_gate_passes_on_the_current_tree(capsys):
    assert gate.main([]) == 0
    printed = capsys.readouterr().out
    assert "static" in printed and "templated" in printed
    assert "problems=[]" in printed


def test_gate_reports_a_regression_when_the_ratchet_is_raised(capsys, monkeypatch):
    monkeypatch.setitem(gate.BASELINE, "static", 1.5)
    assert gate.main([]) == 1
    assert "below the ratchet" in capsys.readouterr().out


def test_json_summary_and_missing_list(capsys):
    assert gate.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["problems"] == []
    assert payload["baseline"] == gate.BASELINE
    assert payload["static"]["translated"] == payload["static"]["total"]
    assert "missing" not in payload["static"]

    assert gate.main(["--list-missing"]) == 0
    listed = capsys.readouterr().out
    assert listed.startswith("# static: 0 untranslated")
    assert "# templated: 0 untranslated" in listed
