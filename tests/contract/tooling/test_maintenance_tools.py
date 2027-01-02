"""Unit tests for maintenance structure inventory."""

import json

from tools.quality import audit_project_structure as aps


def test_audit_project_structure_clean_and_explicit_output(tmp_path, capsys):
    aps.main([])
    summary = json.loads(capsys.readouterr().out)
    assert summary["runtime_modules"] >= 51
    assert summary["missing_module_docstrings"] == []
    assert not (aps.ROOT / "reports").exists()

    out_path = tmp_path / "inventory.json"
    aps.main(["--output", str(out_path)])
    capsys.readouterr()
    full = json.loads(out_path.read_text(encoding="utf-8"))
    assert len(full["modules"]) == summary["runtime_modules"] + summary["maintenance_scripts"]


def test_site_stats_count_untracked_files(monkeypatch):
    """A local run must see what the commit will contain, not only what is already committed.

    Round 20 added two documentation pages, ran the gate while they were still unstaged, and pushed
    what looked green: five CI jobs then failed on `78 != 76`, because `git ls-files --cached` cannot
    see an untracked file. `--others --exclude-standard` closes that gap, and this test keeps the flag
    in the command line.
    """
    from tools.quality import check_site_stats as css

    seen = {}

    class _Result:
        stdout = ""

    def _fake_run(args, **kwargs):
        seen["args"] = list(args)
        return _Result()

    monkeypatch.setattr(css.subprocess, "run", _fake_run)
    css._tracked("docs")
    assert "--others" in seen["args"] and "--exclude-standard" in seen["args"], seen["args"]
    assert "--cached" in seen["args"], seen["args"]
