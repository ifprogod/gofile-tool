"""Private disposable downloads, explicit consent, budgets and sanitized results."""

import json
import os
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import gofile_tool
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.jobs import temp_downloads as td


@pytest.fixture
def invocation(tmp_path, monkeypatch):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    parent = tmp_path / "temporary"
    parent.mkdir()
    (parent / "keep.txt").write_text("unrelated user data")
    listing = tmp_path / "links.txt"
    listing.write_text("https://gofile.io/d/valid\nvalid\n# comment\nother\n")
    return [str(listing), "--temp-root", str(parent), "--lock-dir", str(tmp_path / "locks")]


def output(capsys):
    return json.loads(capsys.readouterr().out)


def test_offline_preview_deduplicates_without_credentials_temp_or_network(
    invocation, capsys, monkeypatch
):
    monkeypatch.setattr(
        gofile_tool, "Gofile", lambda **kwargs: pytest.fail("network client created")
    )
    assert td.main(invocation) == 0
    result = output(capsys)
    assert result["data"]["targets"] == ["valid", "other"]
    assert result["data"]["network_access"] is False
    assert result["data"]["retention_reset"] is None
    assert not Path(invocation[-1]).exists()
    assert td.main(["--unknown", "SECRET"]) == 2
    assert "SECRET" not in json.dumps(output(capsys))


@pytest.mark.parametrize(
    "flags",
    [
        ["--jobs", "0"],
        ["--workers", "1025"],
        ["--jobs", "128", "--workers", "64"],
        ["--max-bytes", "0"],
        ["--min-free-bytes", "-1"],
        ["--retries", "101"],
        ["--deadline", "nan"],
        ["--timeout", "0"],
        ["--limit-rate", "inf"],
        ["--limit-rate", "-1"],
        ["--min-size", "-1"],
        ["--execute"],
        ["--max-bytes", "3", "--unlimited"],
    ],
)
def test_reject_invalid_configuration(invocation, capsys, flags):
    assert td.main(invocation + flags) == 2
    assert output(capsys)["error"]["code"] == "INVALID_INPUT"


def test_missing_budget_hint_names_the_budget_flags(invocation, capsys):
    assert td.main(invocation + ["--execute"]) == 2
    error = output(capsys)["error"]
    assert error["message"] == "Execution requires --max-bytes or explicit --unlimited"
    assert "-b/--max-bytes" in error["suggestion"]
    assert "-U/--unlimited" in error["suggestion"]
    # The code-wide INVALID_INPUT hint talks about --max-files; this failure is about budget.
    assert "max-files" not in error["suggestion"]


def test_invalid_paths_credentials_and_password(invocation, tmp_path, monkeypatch, capsys):
    assert td.main(invocation + ["--temp-root", str(tmp_path / "missing")]) == 2
    output(capsys)
    link = tmp_path / "symlink"
    link.symlink_to(tmp_path, target_is_directory=True)
    assert td.main(invocation + ["--temp-root", str(link)]) == 2
    output(capsys)
    assert td.main(invocation + ["--execute", "--unlimited"]) == 3
    denied = output(capsys)["error"]
    assert denied["code"] == "AUTH_REQUIRED"
    # No target ran, so the specific reason is reported instead of a pointer to absent results.
    assert denied["message"] == "Execution requires an existing account token"
    monkeypatch.setenv("GOFILE_TOKEN", "SYNTHETIC_SECRET")
    assert (
        td.main(invocation + ["--execute", "--unlimited", "--password-env", "MISSING_PASSWORD_VAR"])
        == 2
    )
    output(capsys)
    assert td.main([str(tmp_path / "missing-list")]) == 6
    assert output(capsys)["error"]["code"] == "FILESYSTEM_ERROR"


def fake_client(monkeypatch, *, failure=None, count=1):
    seen = []

    class Client:
        def __init__(self, **kwargs):
            self.cancel_event = kwargs["cancel_event"]
            seen.append(kwargs)

        def download(self, target, directory, **kwargs):
            seen.append((target, directory, kwargs))
            if failure:
                raise failure
            self.limiter.consume(3, time.monotonic() + 30, self.cancel_event)
            Path(directory, "payload.bin").write_bytes(b"abc")
            return [{"ok": True}] * count

    monkeypatch.setattr(gofile_tool, "Gofile", Client)
    return seen


def test_sequential_download_cleanup_and_no_secrets(invocation, capsys, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "SYNTHETIC_SECRET")
    monkeypatch.setenv("TEST_CONTENT_PASS", "PASSWORD_SECRET")
    seen = fake_client(monkeypatch)
    assert (
        td.main(invocation + ["--execute", "--unlimited", "--password-env", "TEST_CONTENT_PASS"])
        == 0
    )
    result = output(capsys)
    assert result["data"]["admitted_payload_bytes"] == 6
    assert result["data"]["observed_payload_bytes"] == 6
    assert result["data"]["temporary_payload_removed"] is True
    assert all(row["status"] == "downloaded" for row in result["data"]["jobs"])
    assert all(row["retention_reset"] is None for row in result["data"]["jobs"])
    assert "SECRET" not in json.dumps(result)
    assert len(list(Path(invocation[2]).iterdir())) == 1
    assert Path(invocation[2], "keep.txt").read_text() == "unrelated user data"
    assert seen[1][2]["password"] == "PASSWORD_SECRET"
    assert not Path(seen[1][1]).exists()


def _age(path: Path, hours: float) -> None:
    stamp = time.time() - hours * 3600
    os.utime(path, (stamp, stamp))


def test_execute_sweeps_stale_temp_dirs_and_warns(invocation, capsys, monkeypatch):
    parent = Path(invocation[2])
    stale = parent / "gft-download-check-killed"
    stale.mkdir()
    _age(stale, 48)
    fresh = parent / "gft-download-check-fresh"
    fresh.mkdir()
    monkeypatch.setenv("GOFILE_TOKEN", "SYNTHETIC_SECRET")
    fake_client(monkeypatch)
    assert td.main(invocation + ["--execute", "--unlimited"]) == 0
    result = output(capsys)
    assert result["warnings"] == [
        "Removed 1 stale gft-download-check-* temp directory older than 24 h "
        "(left behind by a terminated run)"
    ]
    assert not stale.exists()
    assert fresh.exists()
    assert (parent / "keep.txt").read_text() == "unrelated user data"


def test_sweep_failure_is_swallowed_and_never_fails_the_command(tmp_path, monkeypatch) -> None:
    from gofile_tool.jobs.temp_downloads import cleanup as cleanup_module

    def explode(**kwargs):
        raise GofileError("INVALID_INPUT", "sweep boom")

    monkeypatch.setattr(cleanup_module, "cleanup_temp_dirs", explode)
    args = SimpleNamespace(temp_root=str(tmp_path))
    warnings: list[str] = []
    td._sweep_stale_temp_dirs(args, warnings)
    assert warnings == []


def test_sweep_without_matches_adds_no_warning(tmp_path) -> None:
    (tmp_path / "keep.txt").write_text("data")
    args = SimpleNamespace(temp_root=str(tmp_path))
    warnings: list[str] = []
    td._sweep_stale_temp_dirs(args, warnings)
    assert warnings == []
    assert (tmp_path / "keep.txt").exists()


def test_payload_budget_stops_new_targets_and_counts_overshoot(invocation, capsys, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "SYNTHETIC_SECRET")
    fake_client(monkeypatch)
    assert td.main(invocation + ["--execute", "--max-bytes", "3"]) == 5
    data = output(capsys)["data"]
    assert data["admitted_payload_bytes"] == 3
    assert data["jobs"][1]["status"] == "not_started"
    assert td.main(invocation + ["--execute", "--max-bytes", "2"]) == 5
    data = output(capsys)["data"]
    assert data["admitted_payload_bytes"] == 0
    assert data["observed_payload_bytes"] == 3
    assert data["jobs"][0]["error_code"] == "BUDGET_EXCEEDED"


@pytest.mark.parametrize(
    "failure,code",
    [
        (GofileError("ACCESS_DENIED", "SECRET"), "ACCESS_DENIED"),
        (OSError("SECRET"), "FILESYSTEM_ERROR"),
    ],
)
def test_errors_are_sanitized_and_temp_is_removed(invocation, capsys, monkeypatch, failure, code):
    monkeypatch.setenv("GOFILE_TOKEN", "SYNTHETIC_SECRET")
    fake_client(monkeypatch, failure=failure)
    assert td.main(invocation + ["--execute", "--unlimited"]) == 5
    result = output(capsys)
    assert result["data"]["jobs"][0]["error_code"] == code
    # Per-target results exist, so the run-level message stays generic and sanitized.
    assert result["error"]["message"].startswith("Download check did not complete")
    assert "SECRET" not in json.dumps(result)
    assert len(list(Path(invocation[2]).iterdir())) == 1


def test_empty_selection_is_not_a_successful_download(invocation, capsys, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "SYNTHETIC_SECRET")
    fake_client(monkeypatch, count=0)
    assert td.main(invocation + ["--execute", "--unlimited"]) == 5
    assert output(capsys)["data"]["jobs"][0]["status"] == "no_files"


def test_limiter_disk_floor_cancellation_and_deadline(tmp_path, monkeypatch):
    args = td._parser().parse_args(["links", "--max-bytes", "10"])
    signal = td._RunSignal(time.monotonic() + 30)
    limiter = td._PayloadLimiter(args, tmp_path, signal)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: SimpleNamespace(free=0))
    with pytest.raises(GofileError, match="safety margin"):
        limiter.consume(3, signal.end)
    assert signal.is_set()
    assert limiter.observed == 3 and limiter.admitted == 0
    assert td._RunSignal(time.monotonic() - 1).is_set()


def test_thousand_targets_parallel_with_private_token_file(
    invocation, tmp_path, capsys, monkeypatch
):
    Path(invocation[0]).write_text("\n".join(f"code{i}" for i in range(1000)))
    token = tmp_path / "owner.token"
    token.write_text("SYNTHETIC_SECRET\n")
    token.chmod(0o600)
    seen = fake_client(monkeypatch)
    assert (
        td.main(
            invocation + ["--execute", "--unlimited", "--jobs", "4", "--token-file", str(token)]
        )
        == 0
    )
    result = output(capsys)
    assert len(result["data"]["jobs"]) == 1000
    assert result["data"]["admitted_payload_bytes"] == 3000
    assert len(seen) == 2000
    assert len(list(Path(invocation[2]).iterdir())) == 1


def test_overlapping_run_is_busy_and_does_not_download(invocation, capsys, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "SYNTHETIC_SECRET")
    fake_client(monkeypatch)
    with SafeStore(invocation[-1], {"name": "download-check-run"}):
        assert td.main(invocation + ["--execute", "--unlimited"]) == 4
    assert output(capsys)["error"]["code"] == "BUSY"


def test_interrupt_cancels_workers_and_cleans_run(invocation, capsys, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "SYNTHETIC_SECRET")
    fake_client(monkeypatch, failure=KeyboardInterrupt())
    assert td.main(invocation + ["--execute", "--unlimited"]) == 130
    assert output(capsys)["error"]["code"] == "CANCELLED"
    assert len(list(Path(invocation[2]).iterdir())) == 1


def test_help_module_and_expired_start(monkeypatch, tmp_path, capsys):
    import runpy
    import sys

    monkeypatch.setattr(sys, "argv", ["temp_downloads", "--help"])
    monkeypatch.delitem(sys.modules, td.__name__)
    with pytest.raises(SystemExit) as end:
        runpy.run_module(td.__name__, run_name="__main__")
    assert end.value.code == 0
    assert "--unlimited" in capsys.readouterr().out
    args = td._parser().parse_args(["unused"])
    signal = td._RunSignal(time.monotonic() - 1)
    limiter = td._PayloadLimiter(args, tmp_path, signal)
    assert (
        td._download_target(1, "valid", args, tmp_path, limiter, signal, "secret", None)["status"]
        == "not_started"
    )


def test_real_download_engine_against_loopback_fixture(
    fake_service, invocation, capsys, monkeypatch
):
    monkeypatch.setenv("GOFILE_TOKEN", "guest-test-token")
    Path(invocation[0]).write_text("fixture\nmissing\n")
    assert td.main(invocation + ["--execute", "--unlimited", "--auth-mode", "api"]) == 5
    result = output(capsys)
    assert result["data"]["jobs"][0]["status"] == "downloaded"
    assert result["data"]["admitted_payload_bytes"] > 0
    assert result["data"]["jobs"][1]["error_code"] == "NOT_FOUND"
    assert len(list(Path(invocation[2]).iterdir())) == 1


def test_completed_target_is_removed_before_next_starts(invocation, capsys, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "SYNTHETIC_SECRET")
    directories = []

    class Client:
        def __init__(self, **kwargs):
            pass

        def download(self, target, directory, **kwargs):
            assert all(not old.exists() for old in directories)
            directories.append(Path(directory))
            Path(directory, "payload").write_bytes(b"private")
            return [
                {"ok": True},
                {"ok": False, "error": {"code": "INTEGRITY_ERROR", "message": "SECRET"}},
            ]

    monkeypatch.setattr(gofile_tool, "Gofile", Client)
    assert td.main(invocation + ["--execute", "--unlimited"]) == 5
    result = output(capsys)
    assert result["data"]["jobs"][0]["error_codes"] == ["INTEGRITY_ERROR"]
    assert result["data"]["jobs"][0]["failed_files"] == 1
    assert "SECRET" not in json.dumps(result)
    assert all(not old.exists() for old in directories)


@pytest.mark.parametrize(
    "flags", [["--offset", "-1"], ["--take", "0"], ["--offset", "999"], ["--limit-rate", "1e999"]]
)
def test_target_slice_validation(invocation, capsys, flags):
    assert td.main(invocation + flags) == 2
    assert output(capsys)["error"]["code"] == "INVALID_INPUT"


def test_slice_reverse_and_private_report(invocation, tmp_path, capsys):
    report = tmp_path / "report.json"
    assert (
        td.main(
            invocation + ["--reverse", "--take", "2", "--report", str(report), "--deadline", "2h"]
        )
        == 0
    )
    result = output(capsys)
    assert result["data"]["targets"] == ["other", "valid"]
    assert json.loads(report.read_text()) == result
    if os.name == "posix":
        assert report.stat().st_mode & 0o777 == 0o600
    assert td.main(invocation + ["--offset", "1", "--take", "1"]) == 0
    assert output(capsys)["data"]["targets"] == ["other"]
    assert td.main(invocation + ["--report", str(report)]) == 6
    output(capsys)
    assert json.loads(report.read_text()) == result
    assert td.main(invocation + ["--report", str(tmp_path / "missing" / "report.json")]) == 6
    assert output(capsys)["error"]["code"] == "FILESYSTEM_ERROR"


def test_fail_fast_stops_subsequent_target(invocation, monkeypatch, capsys):
    monkeypatch.setenv("GOFILE_TOKEN", "SYNTHETIC_SECRET")
    fake_client(monkeypatch, failure=GofileError("ACCESS_DENIED", "SECRET"))
    assert td.main(invocation + ["--execute", "--unlimited", "--fail-fast"]) == 5
    result = output(capsys)
    assert result["data"]["jobs"][1]["status"] == "not_started"
    assert (
        td.main(invocation + ["--execute", "--unlimited", "--fail-fast", "--continue-on-error"])
        == 5
    )
    assert all(row["status"] == "failed" for row in output(capsys)["data"]["jobs"])


def test_check_output_and_explicit_preview_are_consistent(invocation, capsys):
    assert td.main(invocation + ["-x", "-n", "--format", "plain", "--json"]) == 0
    assert output(capsys)["data"]["preview"] is True
    assert td.main(invocation + ["--format", "auto"]) == 0
    assert output(capsys)["ok"] is True


def test_lock_dir_default_honors_xdg_cache_home(monkeypatch):
    """F110: XDG_CACHE_HOME (absolute) wins for --lock-dir default; relative ignored."""
    from gofile_tool.jobs.temp_downloads import parser as td_parser

    monkeypatch.setenv("XDG_CACHE_HOME", "/tmp/xdg-qa-cache")
    assert td_parser._default_lock_dir() == Path("/tmp/xdg-qa-cache/gofile-tool/download-checks")
    monkeypatch.setenv("XDG_CACHE_HOME", "relative/cache")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("/home/fake")))
    assert td_parser._default_lock_dir() == Path("/home/fake/.cache/gofile-tool/download-checks")
    monkeypatch.delenv("XDG_CACHE_HOME")
    assert td_parser._default_lock_dir() == Path("/home/fake/.cache/gofile-tool/download-checks")
