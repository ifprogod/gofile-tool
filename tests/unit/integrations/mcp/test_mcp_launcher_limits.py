"""MCP launcher numeric bounds and scope-reason reporting."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from gofile_tool.integrations.mcp import launcher


@pytest.mark.parametrize(
    ("flag", "value"),
    [
        ("--max-plan-files", "0"),
        ("--max-plan-files", "10000001"),
        ("--download-workers", "0"),
        ("--download-workers", "1025"),
        ("--download-segments", "0"),
        ("--download-segments", "129"),
        ("--request-timeout", "0"),
        ("--operation-deadline", "0"),
        ("--retries", "-1"),
        ("--retries", "101"),
        ("--max-concurrent", "0"),
        ("--max-result-bytes", "512"),
    ],
)
def test_launcher_rejects_out_of_range_numbers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], flag: str, value: str
) -> None:
    assert launcher.main(["--read-root", str(tmp_path), f"{flag}={value}"]) == 2
    assert flag in capsys.readouterr().err


def test_launcher_bounds_reject_negative_sizes_and_rates(tmp_path: Path) -> None:
    base = {
        "max_plan_files": 1000,
        "max_file_bytes": 1024,
        "download_workers": 2,
        "download_segments": 1,
        "download_rate": 1024.0,
        "request_timeout": 10.0,
        "operation_deadline": 60.0,
        "retries": 0,
        "max_concurrent": 1,
        "max_result_bytes": 128 * 1024,
    }
    assert launcher._bounds_error(SimpleNamespace(**base)) is None
    for field in ("max_file_bytes", "download_rate"):
        bad = dict(base, **{field: -1})
        assert field.replace("_", "-") in launcher._bounds_error(SimpleNamespace(**bad))
    # argparse itself already rejects negative byte sizes and rates before this check.
    for flag in ("--max-file-bytes=-1", "--download-rate=-1"):
        with pytest.raises(SystemExit) as exc:
            launcher.main(["--read-root", str(tmp_path), flag])
        assert exc.value.code == 2


@pytest.mark.skipif(
    importlib.util.find_spec("mcp") is None,
    reason="the scope check runs inside the MCP server, which needs the `mcp` extra",
)
def test_launcher_reports_missing_scope_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GOFILE_TOKEN", "tok")
    rc = launcher.main(
        [
            "--read-root",
            str(tmp_path),
            "--allow-network",
            "--allow-resources",
            "--scope",
            "gofile:plan",
            "--scope",
            "gofile:resources",
        ]
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert "gofile_info requires gofile:read" in err
    assert "gofile_resources requires gofile:resources" not in err
