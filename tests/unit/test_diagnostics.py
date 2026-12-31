"""Diagnostics export: a relative report name lands in the output directory."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from gofile_tool import diagnostics
from gofile_tool.cli.engine import run
from gofile_tool.diagnostics import export_report, local_report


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


def test_platform_support_check_reports_linux_and_macos_as_supported(monkeypatch):
    import sys as _sys

    for platform in ("linux", "darwin"):
        monkeypatch.setattr(_sys, "platform", platform)
        check = next(c for c in local_report(".")["checks"] if c["code"] == "PLATFORM_SUPPORT")
        assert check["status"] == "ok"
        assert "Linux or macOS" in check["remediation"]


def test_platform_support_check_warns_on_an_unsupported_platform(monkeypatch):
    import sys as _sys

    monkeypatch.setattr(_sys, "platform", "win32")
    # `shutil.which` reads `sys.platform` too and would reach for `_winapi` on Linux;
    # pin it so the test asserts the platform check, not the host's PATH.
    monkeypatch.setattr(diagnostics.shutil, "which", lambda name: None)
    report = local_report(".")
    check = next(c for c in report["checks"] if c["code"] == "PLATFORM_SUPPORT")
    assert check["status"] == "warning"
    assert "issue #94" in check["remediation"] and "WSL2" in check["remediation"]
    # The guard string stays honest about the missing POSIX anchor on that platform.
    assert report["filesystem_guard"] in ("posix-dirfd-nofollow", "portable-private-directory")


def test_fix_plan_maps_every_failing_check_to_commands(tmp_path: Path) -> None:
    """A plan lists only the checks that are not ok, each with concrete commands."""
    report = diagnostics.local_report(str(tmp_path / "missing"), proxy="ftp://bad host")
    plan = diagnostics.fix_plan(report)
    codes = [entry["code"] for entry in plan]
    assert "OUTPUT_DIRECTORY" in codes
    assert "PROXY_CONFIGURATION" in codes
    for entry in plan:
        assert entry["commands"], entry["code"]
        assert entry["note"]
    healthy = diagnostics.fix_plan({"checks": [{"code": "X", "status": "ok", "remediation": ""}]})
    assert healthy == []


def test_fix_plan_covers_every_documented_code() -> None:
    """Each mapping names at least one command, and unknown codes degrade to none."""
    for code, commands in diagnostics.FIX_COMMANDS.items():
        assert commands, code
    assert diagnostics.fix_plan(
        {"checks": [{"code": "UNKNOWN", "status": "warning", "remediation": "why"}]}
    ) == [{"code": "UNKNOWN", "status": "warning", "commands": [], "note": "why"}]


def test_doctor_fix_plan_requires_local() -> None:
    envelope, code, _ = run(["doctor", "--fix-plan", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "--fix-plan requires doctor --local" in envelope["error"]["message"]


def test_doctor_local_fix_plan_reports_the_plan(tmp_path: Path) -> None:
    envelope, code, _ = run(["doctor", "--local", "--fix-plan", "-o", str(tmp_path), "--json"])
    assert code == 0
    plan = envelope["data"]["fix_plan"]
    assert isinstance(plan, list)
    for entry in plan:
        assert entry["code"] and isinstance(entry["commands"], list)


def test_rclone_check_ok_when_rclone_on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        diagnostics.shutil, "which", lambda name: "/usr/bin/rclone" if name == "rclone" else None
    )
    check = next(c for c in local_report(".")["checks"] if c["code"] == "RCLONE")
    assert check["status"] == "ok"
    assert "rclone is on PATH" in check["remediation"]
    # The report is meant to be pasteable: a binary path under a home directory would
    # leak the operator's layout, so the check reports presence only.
    assert "/usr/bin/rclone" not in check["remediation"]


def test_rclone_check_warns_and_fix_plan_when_rclone_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(diagnostics.shutil, "which", lambda name: None)
    report = local_report(".")
    check = next(c for c in report["checks"] if c["code"] == "RCLONE")
    assert check["status"] == "warning"
    assert "rclone.org/install" in check["remediation"]
    entry = next(e for e in diagnostics.fix_plan(report) if e["code"] == "RCLONE")
    assert "brew install rclone" in entry["commands"]
    assert any("--protocol webdav" in command for command in entry["commands"])
    # A plan is a list of runnable commands, not links: the guide keeps the install page.
    assert not any(command.startswith("http") for command in entry["commands"])


def test_rclone_check_warns_when_lookup_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_which(name: str) -> None:
        raise AttributeError("NeedCurrentDirectoryForExePath")

    monkeypatch.setattr(diagnostics.shutil, "which", broken_which)
    check = next(c for c in local_report(".")["checks"] if c["code"] == "RCLONE")
    assert check["status"] == "warning"
