"""The Vietnamese coverage ratchet measures the whole runtime package and cannot regress."""

from __future__ import annotations

import json
from pathlib import Path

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


def test_every_translation_states_the_same_flags_and_numbers_as_its_source():
    assert gate.fidelity() == []


def test_fidelity_normalises_locale_numbers():
    assert gate._fidelity_problem("CATALOG", "limit 10,000 files", "giới hạn 10.000 file") == []
    assert (
        gate._fidelity_problem("CATALOG", "1,024 MiB at 2.0 MiB/s", "1.024 MiB ở 2,0 MiB/s") == []
    )


def test_fidelity_reports_a_dropped_flag_and_a_dropped_number():
    dropped_flag = gate._fidelity_problem(
        "CATALOG", "use --token-file instead", "hãy dùng token file thay thế"
    )
    assert dropped_flag == [
        "CATALOG: 'use --token-file instead' -> 'hãy dùng token file thay thế' "
        "(flags lost=['--token-file'] added=[], numbers lost=[] added=[])"
    ]
    dropped_number = gate._fidelity_problem(
        "CATALOG", "retry after 30 seconds", "thử lại sau vài giây"
    )
    assert dropped_number == [
        "CATALOG: 'retry after 30 seconds' -> 'thử lại sau vài giây' "
        "(flags lost=[] added=[], numbers lost=['30'] added=[])"
    ]


def test_fidelity_reports_a_translation_that_invents_a_flag():
    assert gate._fidelity_problem(
        "CATALOG", "local doctor takes no target", "doctor --local không nhận đích"
    ) == [
        "CATALOG: 'local doctor takes no target' -> 'doctor --local không nhận đích' "
        "(flags lost=[] added=['--local'], numbers lost=[] added=[])"
    ]


def test_gate_fails_when_a_translation_diverges(capsys, monkeypatch):
    monkeypatch.setattr(gate, "fidelity", lambda: ["CATALOG: 'a --b' -> 'a' (flags lost=['--b'])"])
    assert gate.main([]) == 1
    printed = capsys.readouterr().out
    assert "state a different set of flags or numbers" in printed
    assert "problems=[]" not in printed


def test_fidelity_covers_the_three_catalogs():
    source = Path(gate.__file__).read_text(encoding="utf-8")
    body = source.split("def fidelity")[1].split("def measure")[0]
    for name in ("CATALOG", "TEMPLATES", "MOUNT_MESSAGES"):
        assert name in body
