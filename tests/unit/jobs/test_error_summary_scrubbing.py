"""Error summaries and the scheduler/watcher scrub URLs and bound the text."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError, error_summary
from gofile_tool.jobs import watcher
from gofile_tool.jobs.scheduler import Scheduler

SECRET_URL = "https://user:pw@store1.gofile.io:8443/download/direct/abc?sig=1"


SCRUBBED_URL = "https://store1.gofile.io:8443/…"


class _WatchClient:
    def require_owner(self) -> None:
        return None


def test_error_summary_scrubs_urls_and_bounds_the_text() -> None:
    assert error_summary(RuntimeError("boom")) == "RuntimeError: boom"
    assert error_summary(TypeError()) == "TypeError"
    assert (
        error_summary(GofileError("NETWORK_ERROR", f"GET {SECRET_URL} failed"))
        == f"GofileError [NETWORK_ERROR]: GET {SCRUBBED_URL} failed"
    )
    assert (
        error_summary(OSError("see http:///path and HTTP://Example.COM/a b"))
        == "OSError: see http://… and HTTP://Example.COM/… b"
    )
    assert error_summary(RuntimeError("x" * 500)).endswith("x" * 199 + "…")
    assert len(error_summary(RuntimeError("x" * 500))) == len("RuntimeError: ") + 200
    assert error_summary(RuntimeError("abcdef"), limit=4) == "RuntimeError: abc…"


def test_scheduler_records_a_scrubbed_summary_and_lets_base_exceptions_through() -> None:
    def failing() -> None:
        raise GofileError("NETWORK_ERROR", f"GET {SECRET_URL} failed")

    scheduler = Scheduler(clock=lambda: 0.0)
    job = scheduler.add("broken", 10, failing)
    expected = f"GofileError [NETWORK_ERROR]: GET {SCRUBBED_URL} failed"
    assert scheduler.run_pending() == [("broken", {"ok": False, "error": expected})]
    assert job.last_error == expected and job.next_run == 10.0

    def interrupted() -> None:
        raise KeyboardInterrupt

    stop_job = scheduler.add("stop", 10, interrupted)
    with pytest.raises(KeyboardInterrupt):
        scheduler.run_pending()
    assert stop_job.last_error is None and stop_job.next_run == 0.0


def test_watch_directory_scrubs_errors_and_treats_directories_as_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "watched"
    source.mkdir()
    (source / "a.txt").write_bytes(b"watch me")
    runs: list[int] = []

    def fake_sync(*args: Any, **kwargs: Any) -> dict[str, Any]:
        runs.append(1)
        return {"uploaded": 1}

    def on_sync(result: dict[str, Any]) -> None:
        if len(runs) == 1:
            # A new empty directory is a tree change that `sync_push` would mirror.
            (source / "empty").mkdir()

    monkeypatch.setattr(watcher, "sync_push", fake_sync)
    result = watcher.watch_directory(
        _WatchClient(), source, "root1", interval=0.01, max_cycles=2, on_sync=on_sync
    )
    assert result["sync_runs"] == 2 and result["errors"] == 0 and result["last_error"] is None

    stop = threading.Event()

    def failing(*args: Any, **kwargs: Any) -> dict[str, Any]:
        stop.set()
        raise GofileError("NETWORK_ERROR", f"GET {SECRET_URL} failed")

    monkeypatch.setattr(watcher, "sync_push", failing)
    failed = watcher.watch_directory(
        _WatchClient(), source, "root1", interval=0.01, max_cycles=0, stop_event=stop
    )
    assert failed["errors"] == 1 and failed["sync_runs"] == 0
    assert failed["last_error"] == f"GofileError [NETWORK_ERROR]: GET {SCRUBBED_URL} failed"
