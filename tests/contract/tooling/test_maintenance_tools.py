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
