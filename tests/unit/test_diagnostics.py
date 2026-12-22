"""Diagnostics export: a relative report name lands in the output directory."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from gofile_tool.diagnostics import export_report


def test_export_report_relative_name_lands_in_output_directory(tmp_path: Path) -> None:
    out = tmp_path / "exports"
    report = export_report("report.json", output=str(out))
    written = out / "report.json"
    assert written.is_file()
    assert stat.S_IMODE(written.stat().st_mode) & 0o077 == 0
    saved = json.loads(written.read_text())
    assert saved["advisory"] is True and saved["telemetry"] is False
    assert report["advisory"] is True and report["network_access"] is False
    with pytest.raises(FileExistsError):
        export_report("report.json", output=str(out))
    # An absolute name ignores `output`.
    absolute = tmp_path / "abs.json"
    export_report(str(absolute), output=str(out))
    assert absolute.is_file()


def test_local_report_token_provider_check_is_ok_when_quickjs_works() -> None:
    from gofile_tool.diagnostics import local_report

    report = local_report(".")
    check = next(c for c in report["checks"] if c["code"] == "TOKEN_PROVIDER")
    assert check["status"] == "ok"  # the dev environment ships the quickjs extra
    assert "gofile-tool[quickjs]" in check["remediation"]


def test_token_provider_warning_when_quickjs_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib.util

    from gofile_tool import diagnostics

    real = importlib.util.find_spec

    def fake(name: str):
        if name == "quickjs":
            return None
        return real(name)

    monkeypatch.setattr(importlib.util, "find_spec", fake)
    report = diagnostics.local_report(".")
    check = next(c for c in report["checks"] if c["code"] == "TOKEN_PROVIDER")
    assert check["status"] == "warning"


def test_token_provider_warning_when_engine_broken(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("quickjs")
    import quickjs

    from gofile_tool import diagnostics

    class _BrokenContext:
        def eval(self, expr: str) -> object:
            raise RuntimeError("engine broken")

    monkeypatch.setattr(quickjs, "Context", _BrokenContext)
    report = diagnostics.local_report(".")
    check = next(c for c in report["checks"] if c["code"] == "TOKEN_PROVIDER")
    assert check["status"] == "warning"
