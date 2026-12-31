"""Offline preflight must not load tokens, mint accounts or leak arbitrary configuration."""

import json
import os
from unittest.mock import Mock

import pytest

from gofile_tool import GofileError, diagnostics
from gofile_tool.cli import engine
from gofile_tool.diagnostics import export_report, local_report


@pytest.fixture
def rclone_present(monkeypatch):
    """Pin the `RCLONE` check (issue #202) so these assertions stay host-independent."""
    monkeypatch.setattr(diagnostics.shutil, "which", lambda name: "/usr/bin/rclone")


@pytest.mark.parametrize(
    "proxy", [None, "http://user:SECRET@localhost:1234", "socks5h://host", "https://host"]
)
def test_safe_allowlist(tmp_path, proxy, rclone_present):
    report = local_report(str(tmp_path), proxy=proxy)
    assert all(c["status"] == "ok" for c in report["checks"])
    assert "SECRET" not in json.dumps(report)
    assert str(tmp_path) not in json.dumps(report)
    assert report["network_access"] is report["credential_access"] is report["telemetry"] is False


@pytest.mark.parametrize(
    "proxy",
    [
        "http://host:bad",
        "http://host:0",
        "file:///etc/passwd",
        "http://",
        "http://host?q=SECRET",
        "http://host#SECRET",
        "http://[broken",
    ],
)
def test_bad_proxy_never_echoed(tmp_path, proxy, rclone_present):
    report = local_report(str(tmp_path / "missing"), proxy=proxy, sandbox=False)
    assert all(
        c["status"] == "warning"
        for c in report["checks"]
        # Engine health, platform support and the rclone lookup are independent of the
        # proxy under test (PR #101, PLATFORM_SUPPORT in #94 phase 0, RCLONE in #202).
        if c["code"] not in ("TOKEN_PROVIDER", "PLATFORM_SUPPORT", "RCLONE")
    )
    assert "SECRET" not in json.dumps(report)


def test_local_cli_no_client_no_token_reads(monkeypatch, tmp_path):
    client = Mock(side_effect=AssertionError("must not construct client"))
    monkeypatch.setattr(engine.runner, "Gofile", client)
    monkeypatch.setenv("GOFILE_TOKEN", "SECRET_ENV")
    monkeypatch.setenv("HTTPS_PROXY", "https://SECRET_PROXY@host")
    output = tmp_path / "diagnostic.json"
    envelope, code, _ = engine.run(
        ["doctor", "--local", "--diagnostic-file", str(output), "--out", str(tmp_path)]
    )
    assert code == 0 and envelope["ok"]
    assert json.loads(output.read_text()) == envelope["data"]
    assert "SECRET" not in output.read_text()
    client.assert_not_called()
    if os.name == "posix":
        assert output.stat().st_mode & 0o777 == 0o600
    assert engine.run(["doctor", "--local"])[1] == 0


@pytest.mark.parametrize(
    "options",
    [
        ["--local", "--token-file", "missing"],
        ["--local", "--token-stdin"],
        ["--local", "--export-token", "missing"],
        ["--local", "--password-env", "SECRET"],
        ["--local", "--network-only"],
        ["--local", "target"],
        ["--diagnostic-file", "missing"],
    ],
)
def test_incompatible_modes_rejected(options):
    envelope, code, _ = engine.run(["doctor", *options])
    assert code == 2 and envelope["error"]["code"] == "INVALID_INPUT"
    assert "SECRET" not in json.dumps(envelope)


def test_local_rejected_for_other_commands():
    assert engine.run(["info", "valid", "--local"])[1] == 2


def test_export_refuses_overwrite_and_symlink(tmp_path):
    output = tmp_path / "report"
    export_report(str(output))
    before = output.read_bytes()
    with pytest.raises(FileExistsError):
        export_report(str(output))
    assert output.read_bytes() == before
    if os.name == "posix":
        link = tmp_path / "link"
        link.symlink_to(output)
        with pytest.raises(GofileError):
            export_report(str(link))
        assert output.read_bytes() == before
