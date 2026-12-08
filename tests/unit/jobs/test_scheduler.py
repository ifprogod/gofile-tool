"""Scheduler: interval parsing, scheduled job loading, run loop."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs import scheduler as scheduler_module
from gofile_tool.jobs.scheduler import Scheduler, load_scheduled_jobs, parse_interval


def test_scheduler_and_scheduled_job_loading(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert parse_interval(5) == 5
    assert parse_interval("2m") == 120
    assert parse_interval("1h") == 3600
    assert parse_interval("1d") == 86400
    assert parse_interval("1s") == 1
    for value in (0, -1, True, "", "xh", "0m"):
        with pytest.raises(GofileError):
            parse_interval(value)
    now = [100.0]
    scheduler = Scheduler(clock=lambda: now[0])
    events: list[str] = []
    scheduler.add("a", 10, lambda: events.append("a") or {"ok": True})
    scheduler.add("b", 10, lambda: events.append("b"), run_immediately=False)
    with pytest.raises(GofileError):
        scheduler.add("a", 10, lambda: None)
    assert scheduler.run_pending()[0][0] == "a"
    now[0] += 10
    assert [name for name, _ in scheduler.run_pending()] == ["a", "b"]

    def broken() -> None:
        raise RuntimeError("boom")

    scheduler.add("broken", 1, broken)
    now[0] += 10
    results = scheduler.run_pending()
    assert any(isinstance(result, dict) and not result["ok"] for _, result in results)
    assert scheduler.jobs[2].last_error
    stop = threading.Event()
    stop.set()
    assert scheduler.run_forever(stop) == 0
    scheduler.run_forever(threading.Event(), max_iterations=1)
    with pytest.raises(GofileError):
        scheduler.run_forever(threading.Event(), poll_seconds=0, max_iterations=1)
    source = tmp_path / "source"
    source.mkdir()
    spec = tmp_path / "job.json"
    spec.write_text(
        json.dumps({"name": "n", "source": str(source), "folder_id": "f", "schedule": "1m"})
    )

    monkeypatch.setattr(
        "gofile_tool.jobs.backup_spec.run_backup_job", lambda client, job: {"ok": True}
    )
    loaded = load_scheduled_jobs(spec, object(), scheduler)
    assert loaded[0].name == "n"
    scheduler.run_pending()
    no_schedule = tmp_path / "nosched.json"
    no_schedule.write_text(json.dumps({"name": "n2", "source": str(source), "folder_id": "f"}))
    with pytest.raises(GofileError):
        load_scheduled_jobs(no_schedule, object(), scheduler)


def test_scheduler_wait_branch() -> None:
    scheduler = scheduler_module.Scheduler()
    scheduler.run_forever(scheduler_module.threading.Event(), poll_seconds=0.001, max_iterations=2)


def test_scheduler_schedules_from_completion_not_from_start() -> None:
    now = [100.0]
    events: list[str] = []

    def slow() -> dict[str, bool]:
        events.append("slow")
        now[0] += 30.0  # the job overruns its 10 s interval
        return {"ok": True}

    scheduler = Scheduler(clock=lambda: now[0])
    job = scheduler.add("slow", 10, slow)
    assert scheduler.run_pending() == [("slow", {"ok": True})]
    # Not due again immediately: the next run is an interval after completion.
    assert job.next_run == 140.0
    assert scheduler.run_pending() == []
    assert events == ["slow"]
    now[0] = 140.0
    assert [name for name, _ in scheduler.run_pending()] == ["slow"]
    assert job.next_run == 180.0

    later = [0.0]

    def broken() -> None:
        later[0] += 5
        raise RuntimeError("boom")

    scheduler2 = Scheduler(clock=lambda: later[0])
    failing = scheduler2.add("broken", 1, broken)
    assert scheduler2.run_pending() == [("broken", {"ok": False, "error": "RuntimeError: boom"})]
    assert failing.next_run == 6.0 and failing.last_error == "RuntimeError: boom"
    assert failing.last_result is None
