"""Daemon configuration, journal loop, status summary, and CLI dispatch."""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
from pathlib import Path

import pytest

from gofile_tool.cli.engine import run
from gofile_tool.errors import GofileError
from gofile_tool.jobs.daemon import daemon_status, load_daemon_config, run_daemon
from gofile_tool.jobs.daemon.config import DaemonJob
from gofile_tool.jobs.daemon.runner import (
    _child_argv,
    _execute,
    _install_stop_handlers,
    _restore_handlers,
    default_state_dir,
    read_journal,
    run_daemon_command,
)


def _write_config(path: Path, payload: object, *, suffix: str = ".json") -> Path:
    target = path.with_suffix(suffix)
    if suffix == ".json":
        target.write_text(json.dumps(payload), encoding="utf-8")
    else:
        target.write_text(payload if isinstance(payload, str) else "", encoding="utf-8")
    return target


# --------------------------------------------------------------------------- config loading


def test_load_json_config_full_shape(tmp_path: Path) -> None:
    config = _write_config(
        tmp_path / "daemon",
        {
            "version": 1,
            "jobs": [
                {"name": "mirror", "command": ["gft", "doctor", "--local"], "interval": "15m"},
                {
                    "name": "drain",
                    "command": ["gft", "queue", "drain"],
                    "interval": 300,
                    "timeout": "10m",
                },
            ],
        },
    )
    jobs = load_daemon_config(config)
    assert jobs == [
        DaemonJob("mirror", ("gft", "doctor", "--local"), 900, None),
        DaemonJob("drain", ("gft", "queue", "drain"), 300, 600.0),
    ]


def test_load_toml_config(tmp_path: Path) -> None:
    config = _write_config(
        tmp_path / "daemon",
        '[[jobs]]\nname = "daily"\ncommand = ["gft", "doctor", "--local"]\ninterval = "1h"\n',
        suffix=".toml",
    )
    jobs = load_daemon_config(config)
    assert jobs[0].name == "daily" and jobs[0].interval_seconds == 3600


def test_config_syntax_errors_are_schema_errors(tmp_path: Path) -> None:
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{", encoding="utf-8")
    with pytest.raises(GofileError, match="JSON is malformed"):
        load_daemon_config(bad_json)
    bad_toml = tmp_path / "bad.toml"
    bad_toml.write_text("jobs = [", encoding="utf-8")
    with pytest.raises(GofileError, match="TOML is malformed"):
        load_daemon_config(bad_toml)


def test_config_rejects_missing_file_suffix_and_symlink(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="not a regular file"):
        load_daemon_config(tmp_path / "absent.json")
    wrong = tmp_path / "daemon.txt"
    wrong.write_text("{}", encoding="utf-8")
    with pytest.raises(GofileError, match="must be .json or .toml"):
        load_daemon_config(wrong)
    real = _write_config(tmp_path / "real", {"jobs": []})
    link = tmp_path / "link.json"
    link.symlink_to(real)
    with pytest.raises(GofileError, match="not a regular file"):
        load_daemon_config(link)


def test_config_rejects_root_shapes(tmp_path: Path) -> None:
    root_list = _write_config(tmp_path / "list", [1, 2])
    with pytest.raises(GofileError, match="root must be an object"):
        load_daemon_config(root_list)
    unknown = _write_config(tmp_path / "unknown", {"jobs": [], "extra": 1})
    with pytest.raises(GofileError, match="Unknown daemon config fields"):
        load_daemon_config(unknown)
    version = _write_config(tmp_path / "version", {"version": 2, "jobs": []})
    with pytest.raises(GofileError, match="Unsupported daemon config version"):
        load_daemon_config(version)
    missing_jobs = _write_config(tmp_path / "nojobs", {"version": 1})
    with pytest.raises(GofileError, match="non-empty jobs list"):
        load_daemon_config(missing_jobs)
    empty_jobs = _write_config(tmp_path / "emptyjobs", {"jobs": []})
    with pytest.raises(GofileError, match="non-empty jobs list"):
        load_daemon_config(empty_jobs)


def test_config_rejects_bad_job_entries(tmp_path: Path) -> None:
    def config_with(entry: object) -> Path:
        return _write_config(tmp_path / "job", {"jobs": [entry]})

    with pytest.raises(GofileError, match="must be an object"):
        load_daemon_config(config_with("nope"))
    with pytest.raises(GofileError, match="Unknown daemon job fields"):
        load_daemon_config(config_with({"name": "a", "command": ["x"], "interval": "1m", "x": 1}))
    with pytest.raises(GofileError, match="non-empty name"):
        load_daemon_config(config_with({"name": " ", "command": ["x"], "interval": "1m"}))
    with pytest.raises(GofileError, match="command list"):
        load_daemon_config(config_with({"name": "a", "command": [], "interval": "1m"}))
    with pytest.raises(GofileError, match="command list"):
        load_daemon_config(config_with({"name": "a", "command": ["ok", ""], "interval": "1m"}))
    with pytest.raises(GofileError, match="requires an interval"):
        load_daemon_config(config_with({"name": "a", "command": ["x"]}))
    with pytest.raises(GofileError, match="Invalid schedule interval"):
        load_daemon_config(config_with({"name": "a", "command": ["x"], "interval": "soon"}))
    with pytest.raises(GofileError, match="invalid timeout"):
        load_daemon_config(
            config_with({"name": "a", "command": ["x"], "interval": "1m", "timeout": "abc"})
        )
    with pytest.raises(GofileError, match="timeout must be positive"):
        load_daemon_config(
            config_with({"name": "a", "command": ["x"], "interval": "1m", "timeout": "0s"})
        )


def test_config_rejects_duplicate_names(tmp_path: Path) -> None:
    config = _write_config(
        tmp_path / "dup",
        {
            "jobs": [
                {"name": "a", "command": ["x"], "interval": "1m"},
                {"name": "a", "command": ["y"], "interval": "2m"},
            ]
        },
    )
    with pytest.raises(GofileError, match="Duplicate daemon job name"):
        load_daemon_config(config)


# --------------------------------------------------------------------------- runner internals


def test_default_state_dir_honors_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    assert default_state_dir() == tmp_path / "xdg" / "gofile-tool" / "daemon"
    monkeypatch.delenv("XDG_STATE_HOME")
    assert default_state_dir() == Path.home() / ".local" / "state" / "gofile-tool" / "daemon"


def test_child_argv_rewrites_gft_and_passes_through() -> None:
    assert _child_argv(("gft", "doctor", "--local")) == [
        sys.executable,
        "-m",
        "gofile_tool",
        "doctor",
        "--local",
    ]
    assert _child_argv(("/bin/echo", "hi")) == ["/bin/echo", "hi"]


def test_read_journal_skips_missing_corrupt_and_non_object(tmp_path: Path) -> None:
    missing = tmp_path / "absent.jsonl"
    assert read_journal(missing) == []
    journal = tmp_path / "journal.jsonl"
    journal.write_text(
        '{"job": "a", "ok": true}\n\nnot-json\n[1, 2]\n{"job": "b", "ok": false}\n',
        encoding="utf-8",
    )
    entries = read_journal(journal)
    assert [entry["job"] for entry in entries] == ["a", "b"]


def test_execute_success_failure_timeout_and_oserror(tmp_path: Path) -> None:
    journal = tmp_path / "journal.jsonl"
    now = iter([10.0, 10.5, 20.0, 20.25, 30.0, 30.1, 40.0, 40.05]).__next__
    ok_job = DaemonJob("ok", (sys.executable, "-c", "pass"), 1)
    result = _execute(ok_job, journal, now=now)
    assert result == {"ok": True, "exit_code": 0, "error": None}
    fail_job = DaemonJob("fail", (sys.executable, "-c", "raise SystemExit(3)"), 1)
    result = _execute(fail_job, journal, now=now)
    assert result == {"ok": False, "exit_code": 3, "error": None}
    slow_job = DaemonJob(
        "slow", (sys.executable, "-c", "import time; time.sleep(5)"), 1, timeout_seconds=0.05
    )
    result = _execute(slow_job, journal, now=now)
    assert result == {"ok": False, "exit_code": None, "error": "timeout"}
    missing_job = DaemonJob("gone", ("/nonexistent/gft-binary",), 1)
    result = _execute(missing_job, journal, now=now)
    assert result["ok"] is False and result["error"] == "FileNotFoundError"
    entries = read_journal(journal)
    assert [entry["job"] for entry in entries] == ["ok", "fail", "slow", "gone"]
    assert entries[2]["error"] == "timeout" and entries[3]["exit_code"] is None


def test_signal_handlers_install_invoke_and_restore() -> None:
    stop = threading.Event()
    previous = _install_stop_handlers(stop)
    assert set(previous) == {signal.SIGTERM, signal.SIGINT}
    handler = signal.getsignal(signal.SIGTERM)
    assert callable(handler)
    handler(signal.SIGTERM, None)  # type: ignore[operator]
    assert stop.is_set()
    _restore_handlers(previous)
    assert signal.getsignal(signal.SIGTERM) is previous[signal.SIGTERM]


def test_signal_handlers_absent_outside_main_thread() -> None:
    captured: dict[int, object] = {}

    def in_thread() -> None:
        captured["previous"] = _install_stop_handlers(threading.Event())
        _restore_handlers({signal.SIGTERM: signal.default_int_handler})

    worker = threading.Thread(target=in_thread)
    worker.start()
    worker.join()
    assert captured["previous"] == {}


# --------------------------------------------------------------------------- run + status


def test_run_daemon_once_writes_journal_and_status(tmp_path: Path) -> None:
    state = tmp_path / "state"
    job = DaemonJob("hello", (sys.executable, "-c", "pass"), 60, timeout_seconds=30.0)
    result = run_daemon([job], state_dir=state, once=True, install_signals=False)
    assert result["iterations"] == 1
    assert result["state_dir"] == str(state)
    assert result["journal"] == str(state / "journal.jsonl")
    assert result["jobs"] == [{"name": "hello", "interval_seconds": 60, "timeout_seconds": 30.0}]
    entries = read_journal(state / "journal.jsonl")
    assert len(entries) == 1 and entries[0]["ok"] is True


def test_daemon_status_aggregates_and_handles_empty(tmp_path: Path) -> None:
    empty = daemon_status(state_dir=tmp_path / "fresh")
    assert empty["total_runs"] == 0 and empty["jobs"] == {}
    state = tmp_path / "state"
    journal = state / "journal.jsonl"
    state.mkdir()
    journal.write_text(
        '{"job": "a", "ok": true}\n{"job": "a", "ok": false}\n{"ok": false}\n',
        encoding="utf-8",
    )
    status = daemon_status(state_dir=state)
    assert status["total_runs"] == 3
    assert status["jobs"]["a"] == {
        "runs": 2,
        "failures": 1,
        "last": {"job": "a", "ok": False},
    }
    assert status["jobs"]["unknown"]["runs"] == 1


# --------------------------------------------------------------------------- command dispatch


def _namespace(**overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {"target": None, "config_file": None, "once": False}
    values.update(overrides)
    return argparse.Namespace(**values)  # type: ignore[arg-type]


def test_run_daemon_command_requires_config_and_action(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="requires --config-file"):
        run_daemon_command(_namespace(target="run"))
    with pytest.raises(GofileError, match="'run' or 'status'"):
        run_daemon_command(_namespace(target="restart"))
    status = run_daemon_command(_namespace(target="status"))
    assert status["total_runs"] == 0


def test_run_daemon_command_run_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    config = _write_config(
        tmp_path / "daemon",
        {"jobs": [{"name": "quiet", "command": [sys.executable, "-c", "pass"], "interval": "1m"}]},
    )
    result = run_daemon_command(_namespace(target="run", config_file=str(config), once=True))
    assert result["iterations"] == 1
    assert result["state_dir"] == str(tmp_path / "xdg" / "gofile-tool" / "daemon")
    assert Path(result["journal"]).is_file()


def test_engine_dispatches_daemon_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    envelope, code, _ = run(["daemon", "status", "--json"])
    assert code == 0 and envelope["ok"]
    assert envelope["data"]["total_runs"] == 0
