"""Daemon loop: run due jobs as subprocesses, journal every run, stop cleanly on signals."""

from __future__ import annotations

import json
import os
import signal
import subprocess  # nosec B404  # the daemon runs operator-configured child commands
import sys
import threading
import time
from argparse import Namespace
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.jobs.daemon.config import DaemonJob, load_daemon_config
from gofile_tool.jobs.scheduler import Scheduler


def default_state_dir() -> Path:
    """Return `$XDG_STATE_HOME/gofile-tool/daemon` (or the home fallback)."""
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "gofile-tool" / "daemon"


def _child_argv(command: Sequence[str]) -> list[str]:
    """Resolve `gft ...` through the current interpreter so the child needs no PATH entry."""
    if command and command[0] == "gft":
        return [sys.executable, "-m", "gofile_tool", *command[1:]]
    return list(command)


def _append_journal(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")


def read_journal(path: Path) -> list[dict[str, Any]]:
    """Return every parseable journal line; a corrupt line is skipped, not fatal."""
    if not path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def _execute(job: DaemonJob, journal: Path, *, now: Callable[[], float]) -> dict[str, Any]:
    """Run one child process, append its journal entry, and return the bounded result."""
    started = now()
    exit_code: int | None = None
    failure: str | None = None
    try:
        exit_code = subprocess.run(  # nosec B603  # argv comes from the operator's own config file
            _child_argv(job.command),
            timeout=job.timeout_seconds,
            check=False,
        ).returncode
    except subprocess.TimeoutExpired:
        failure = "timeout"
    except OSError as exc:
        failure = type(exc).__name__
    finished = now()
    entry: dict[str, Any] = {
        "job": job.name,
        "started_at": started,
        "finished_at": finished,
        "duration_seconds": round(finished - started, 3),
        "exit_code": exit_code,
        "ok": exit_code == 0 and failure is None,
    }
    if failure is not None:
        entry["error"] = failure
    _append_journal(journal, entry)
    return {"ok": entry["ok"], "exit_code": exit_code, "error": failure}


def _install_stop_handlers(stop: threading.Event) -> dict[int, Any]:
    """Route SIGTERM/SIGINT to the stop event; return the previous handlers."""
    previous: dict[int, Any] = {}

    def request_stop(signum: int, frame: object) -> None:
        stop.set()

    for candidate in (signal.SIGTERM, signal.SIGINT):
        try:
            previous[candidate] = signal.signal(candidate, request_stop)
        except ValueError:
            continue  # not the main thread (unit tests); the loop still honors stop directly
    return previous


def _restore_handlers(previous: dict[int, Any]) -> None:
    for candidate, handler in previous.items():
        try:
            signal.signal(candidate, handler)
        except ValueError:
            continue


def run_daemon(
    jobs: Sequence[DaemonJob],
    *,
    state_dir: Path | None = None,
    once: bool = False,
    poll_seconds: float = 1.0,
    install_signals: bool = True,
) -> dict[str, Any]:
    """Run the scheduler loop over `jobs`; `once` executes a single due pass and returns."""
    state = Path(state_dir) if state_dir is not None else default_state_dir()
    state.mkdir(parents=True, exist_ok=True)
    journal = state / "journal.jsonl"
    scheduler = Scheduler()
    for job in jobs:

        def _callback(bound: DaemonJob = job, journal_path: Path = journal) -> dict[str, Any]:
            return _execute(bound, journal_path, now=time.time)

        scheduler.add(job.name, job.interval_seconds, _callback)
    stop = threading.Event()
    previous = _install_stop_handlers(stop) if install_signals else {}
    try:
        iterations = scheduler.run_forever(
            stop, poll_seconds=poll_seconds, max_iterations=1 if once else None
        )
    finally:
        _restore_handlers(previous)
    return {
        "state_dir": str(state),
        "journal": str(journal),
        "iterations": iterations,
        "jobs": [
            {
                "name": job.name,
                "interval_seconds": job.interval_seconds,
                "timeout_seconds": job.timeout_seconds,
            }
            for job in jobs
        ],
    }


def daemon_status(*, state_dir: Path | None = None) -> dict[str, Any]:
    """Summarize the journal: totals plus runs, failures, and the last entry per job."""
    state = Path(state_dir) if state_dir is not None else default_state_dir()
    journal = state / "journal.jsonl"
    entries = read_journal(journal)
    jobs: dict[str, dict[str, Any]] = {}
    for entry in entries:
        name = str(entry.get("job", "unknown"))
        summary = jobs.setdefault(name, {"runs": 0, "failures": 0, "last": None})
        summary["runs"] += 1
        if not entry.get("ok"):
            summary["failures"] += 1
        summary["last"] = entry
    return {
        "state_dir": str(state),
        "journal": str(journal),
        "total_runs": len(entries),
        "jobs": jobs,
    }


def run_daemon_command(args: Namespace) -> dict[str, Any]:
    """Dispatch `gft daemon run|status` from the expansion-command engine."""
    action = args.target
    if action == "status":
        return daemon_status()
    if action != "run":
        raise GofileError("INVALID_INPUT", "daemon action must be 'run' or 'status'")
    config_file = getattr(args, "config_file", None)
    if not config_file:
        raise GofileError("INVALID_INPUT", "gft daemon run requires --config-file FILE")
    jobs = load_daemon_config(config_file)
    return run_daemon(jobs, once=bool(getattr(args, "once", False)))
