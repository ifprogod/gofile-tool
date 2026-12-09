"""Small dependency-free scheduler for declarative backup jobs.

The scheduler is intentionally embeddable: callers can run one due iteration
from cron/systemd, or keep the optional loop alive with a stop event.

Only `Exception` is caught per job: `BaseException` (`KeyboardInterrupt`,
`SystemExit`) deliberately propagates so a stop request ends the loop at once.
A failure is recorded as a bounded, URL-scrubbed summary (`error_summary`), never as
raw exception text; the callback's exception itself is the only full-detail record.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from gofile_tool.errors import GofileError, error_summary

_INTERVAL = re.compile(r"^(\d+)([smhd])$")
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_interval(value: str | int) -> int:
    """Return the interval in seconds from an integer or a `30s`, `5m`, `2h`, `1d` value."""
    if isinstance(value, bool):
        raise GofileError("INVALID_INPUT", "Schedule interval must be a positive integer")
    if isinstance(value, int):
        if value <= 0:
            raise GofileError("INVALID_INPUT", "Schedule interval must be positive")
        return value
    match = _INTERVAL.match(value.strip().lower())
    if not match:
        raise GofileError("INVALID_INPUT", f"Invalid schedule interval: {value!r}")
    amount = int(match.group(1))
    if amount <= 0:
        raise GofileError("INVALID_INPUT", "Schedule interval must be positive")
    return amount * _UNIT_SECONDS[match.group(2)]


@dataclass
class ScheduledJob:
    """One registered job with its interval, next run, and last outcome."""

    name: str
    interval_seconds: int
    callback: Callable[[], Any]
    next_run: float = 0.0
    last_result: Any = None
    last_error: Optional[str] = None


class Scheduler:
    """Run registered jobs when they are due, in one pass or in a loop."""

    def __init__(self, *, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self.jobs: list[ScheduledJob] = []

    def add(
        self,
        name: str,
        interval: str | int,
        callback: Callable[[], Any],
        *,
        run_immediately: bool = True,
    ) -> ScheduledJob:
        """Register one job and return it; a duplicate name is a collision."""
        if any(job.name == name for job in self.jobs):
            raise GofileError("COLLISION", f"Scheduled job already exists: {name}")
        seconds = parse_interval(interval)
        job = ScheduledJob(
            name=name,
            interval_seconds=seconds,
            callback=callback,
            next_run=self.clock() if run_immediately else self.clock() + seconds,
        )
        self.jobs.append(job)
        return job

    def run_pending(self) -> list[tuple[str, Any]]:
        """Run every due job once and return each job's name and result."""
        now = self.clock()
        results: list[tuple[str, Any]] = []
        for job in self.jobs:
            if job.next_run > now:
                continue
            try:
                job.last_result = job.callback()
                job.last_error = None
                results.append((job.name, job.last_result))
            except Exception as exc:  # scheduler keeps other jobs alive
                job.last_error = error_summary(exc)
                results.append((job.name, {"ok": False, "error": job.last_error}))
            # Schedule from completion, not from the timestamp taken before any callback
            # ran: a job slower than its interval would otherwise be due again at once
            # and run back-to-back for as long as it keeps overrunning.
            job.next_run = self.clock() + job.interval_seconds
        return results

    def run_forever(
        self,
        stop_event: threading.Event,
        *,
        poll_seconds: float = 1.0,
        max_iterations: Optional[int] = None,
    ) -> int:
        """Run due jobs until the stop event is set; return the number of iterations."""
        if poll_seconds <= 0:
            raise GofileError("INVALID_INPUT", "poll_seconds must be positive")
        iterations = 0
        while not stop_event.is_set():
            self.run_pending()
            iterations += 1
            if max_iterations is not None and iterations >= max_iterations:
                break
            stop_event.wait(poll_seconds)
        return iterations


def load_scheduled_jobs(path: str | Path, client: Any, scheduler: Scheduler) -> list[ScheduledJob]:
    """Load one job spec and register its callback on ``scheduler``."""
    from gofile_tool.jobs.backup_spec import load_job_spec, run_backup_job

    job = load_job_spec(path)
    if not job.schedule:
        raise GofileError("INVALID_INPUT", f"Backup job {job.name!r} has no schedule")

    def run_job(bound_job: Any = job) -> Any:
        """Run the bound backup job with the bound client."""
        return run_backup_job(client, bound_job)

    return [scheduler.add(job.name, job.schedule, run_job)]
