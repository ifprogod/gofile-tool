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
