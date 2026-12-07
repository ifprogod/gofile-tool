"""N-10 audit round: watcher resilience, scheduler drift, webhook delivery, journal integrity."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import threading
import types
from argparse import Namespace
from pathlib import Path
from typing import Any, Optional

import pytest
import requests

from gofile_tool.errors import GofileError
from gofile_tool.jobs import watcher, webhooks
from gofile_tool.jobs.journal import (
    Journal,
    SQLiteJournal,
    _read_sqlite_snapshot,
    job_status,
)
from gofile_tool.jobs.reconcile import _backup_sqlite, reconcile_upload_job
from gofile_tool.jobs.scheduler import Scheduler

# --------------------------------------------------------------------------------------
# jobs/watcher.py
# --------------------------------------------------------------------------------------


class _WatchClient:
    def require_owner(self) -> None:
        return None


def _watched(tmp_path: Path) -> Path:
    source = tmp_path / "watched"
    source.mkdir()
    (source / "a.txt").write_bytes(b"watch me")
    return source


def test_watch_directory_survives_failed_cycles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _watched(tmp_path)
    stop = threading.Event()
    calls: list[int] = []
    errors: list[Exception] = []

    def flaky(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(1)
        if len(calls) == 1:
            raise GofileError("NETWORK_ERROR", "boom")
        stop.set()
        return {"uploaded": 2}

    monkeypatch.setattr(watcher, "sync_push", flaky)
    result = watcher.watch_directory(
        _WatchClient(),
        source,
        "root1",
        interval=0.01,
        max_cycles=0,
        on_error=errors.append,
        stop_event=stop,
    )
    # The failed cycle is retried, not fatal, and the result reports it.
    assert result["ok"] is True and result["cycles"] == 2
    assert result["sync_runs"] == 1 and result["total_uploaded"] == 2
    assert result["errors"] == 1 and "boom" in result["last_error"]
    assert [type(error).__name__ for error in errors] == ["GofileError"]

    # A vanished file (OSError) without an error hook still keeps the loop alive.
    stop2 = threading.Event()

    def vanishing(*args: Any, **kwargs: Any) -> dict[str, Any]:
        stop2.set()
        raise FileNotFoundError(2, "vanished")

    monkeypatch.setattr(watcher, "sync_push", vanishing)
    result2 = watcher.watch_directory(
        _WatchClient(), source, "root1", interval=0.01, max_cycles=0, stop_event=stop2
    )
    assert result2["errors"] == 1 and result2["sync_runs"] == 0
    assert "FileNotFoundError" in result2["last_error"]

    # A file that disappears while the tree is being inspected is the same class of error.
    stop3 = threading.Event()

    def ghost(root: Path, **kwargs: Any) -> dict[str, Any]:
        stop3.set()
        return {"files": [{"path": "ghost.txt"}]}

    monkeypatch.setattr(watcher, "plan_upload", ghost)
    result3 = watcher.watch_directory(
        _WatchClient(), source, "root1", interval=0.01, max_cycles=0, stop_event=stop3
    )
    assert result3["errors"] == 1 and "FileNotFoundError" in result3["last_error"]


def test_watch_directory_bounded_runs_still_fail_fast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _watched(tmp_path)

    def denied(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise GofileError("ACCESS_DENIED", "not the owner")

    monkeypatch.setattr(watcher, "sync_push", denied)
    with pytest.raises(GofileError) as caught:
        watcher.watch_directory(_WatchClient(), source, "root1", max_cycles=3)
    assert caught.value.code == "ACCESS_DENIED"

    def vanished(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise FileNotFoundError(2, "vanished")

    monkeypatch.setattr(watcher, "sync_push", vanished)
    with pytest.raises(FileNotFoundError):
        watcher.watch_directory(_WatchClient(), source, "root1", max_cycles=1)


def test_watch_command_reports_continuous_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from gofile_tool.cli import v030_handlers

    captured: dict[str, Any] = {}

    def fake_watch(client: Any, target: str, folder_id: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        captured["target"] = target
        captured["folder_id"] = folder_id
        kwargs["on_error"](GofileError("NETWORK_ERROR", "upstream down"))
        return {"errors": 1}

    monkeypatch.setattr(watcher, "watch_directory", fake_watch)
    args = Namespace(
        folder_id="root1",
        target="watched",
        workers=512,
        watch_interval=0.25,
        max_cycles=0,
        hash_cache="hc.db",
    )
    result = v030_handlers.run_watch_command(_WatchClient(), args, {"include": ["*.txt"]})
    assert result == {"errors": 1}
    assert captured["interval"] == 0.25 and captured["max_cycles"] == 0
    assert captured["workers"] == 256 and captured["hash_cache"] == "hc.db"
    assert captured["include"] == ["*.txt"]
    assert "gft watch: upstream down" in capsys.readouterr().err


# --------------------------------------------------------------------------------------
# jobs/scheduler.py
# --------------------------------------------------------------------------------------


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


# --------------------------------------------------------------------------------------
# jobs/webhooks.py
# --------------------------------------------------------------------------------------


class _HookResponse:
    def __init__(self, status: int, headers: Optional[dict[str, str]] = None) -> None:
        self.status_code = status
        self.headers = headers or {}

    def __enter__(self) -> "_HookResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _HookSession:
    def __init__(self, statuses: list[Any], headers: Optional[dict[str, str]] = None) -> None:
        self.statuses = list(statuses)
        self.headers = headers or {}
        self.posts = 0
        self.redirects: list[bool] = []

    def __enter__(self) -> "_HookSession":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def post(
        self,
        url: str,
        data: bytes,
        headers: dict[str, str],
        timeout: float,
        allow_redirects: bool = True,
    ) -> _HookResponse:
        self.posts += 1
        self.redirects.append(allow_redirects)
        status = self.statuses[min(self.posts - 1, len(self.statuses) - 1)]
        if isinstance(status, Exception):
            raise status
        return _HookResponse(status, self.headers)


def _send(session: _HookSession, **kwargs: Any) -> dict[str, Any]:
    return webhooks.send_webhook(
        "https://example.com/hook", "gft.test", {"a": 1}, session_factory=lambda: session, **kwargs
    )


def test_webhook_retries_only_transient_failures() -> None:
    delays: list[float] = []
    session = _HookSession([429, 204], {"Retry-After": "5"})
    assert _send(session, sleep=delays.append) == {
        "ok": True,
        "status_code": 204,
        "signed": False,
        "attempts": 2,
    }
    assert delays == [5.0] and session.posts == 2
    assert session.redirects == [False, False]

    # Malformed Retry-After falls back to exponential backoff.
    delays.clear()
    session = _HookSession([500, 503], {"Retry-After": "soon"})
    with pytest.raises(GofileError) as failed:
        _send(session, sleep=delays.append)
    assert failed.value.code == "NETWORK_ERROR" and failed.value.retryable is True
    assert delays == [1.0, 2.0] and session.posts == 3

    # An unreasonable Retry-After is capped.
    delays.clear()
    session = _HookSession([429, 429, 429], {"Retry-After": "999"})
    with pytest.raises(GofileError) as throttled:
        _send(session, sleep=delays.append)
    assert throttled.value.code == "RATE_LIMIT" and delays == [30.0, 30.0]

    # Connection errors are retried unless the budget is zero.
    delays.clear()
    session = _HookSession([requests.RequestException("reset")])
    with pytest.raises(GofileError) as offline:
        _send(session, retries=0, sleep=delays.append)
    assert offline.value.code == "NETWORK_ERROR" and session.posts == 1 and delays == []


def test_webhook_permanent_failures_are_not_retried() -> None:
    for status, code in (
        (401, "ACCESS_DENIED"),
        (403, "ACCESS_DENIED"),
        (400, "API_ERROR"),
        (404, "API_ERROR"),
        # A redirect is a failure, never a reason to replay the signed body elsewhere.
        (302, "API_ERROR"),
    ):
        session = _HookSession([status])
        with pytest.raises(GofileError) as caught:
            _send(session, sleep=lambda _: None)
        assert caught.value.code == code and caught.value.http_status == status
        assert session.posts == 1 and session.redirects == [False]
    for bad in (-1, True, "2"):
        with pytest.raises(GofileError) as invalid:
            _send(_HookSession([204]), retries=bad)
        assert invalid.value.code == "INVALID_INPUT"


# --------------------------------------------------------------------------------------
# jobs/journal.py
# --------------------------------------------------------------------------------------


def _write_meta(db_path: Path, **meta: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("CREATE TABLE directories (path TEXT PRIMARY KEY, folder_id TEXT NOT NULL)")
    conn.execute(
        "CREATE TABLE files (path TEXT PRIMARY KEY, sha256 TEXT NOT NULL, md5 TEXT NOT NULL, "
        "size INTEGER NOT NULL, state TEXT NOT NULL, file_id TEXT)"
    )
    for key, value in meta.items():
        conn.execute("INSERT INTO meta VALUES (?, ?)", (key, value))
    conn.commit()
    conn.close()


def test_sqlite_journal_open_failure_is_structured(tmp_path: Path) -> None:
    garbage = tmp_path / "garbage"
    garbage.mkdir()
    (garbage / "state.sqlite3").write_bytes(b"not a sqlite file at all")
    journal = SQLiteJournal(garbage)
    with pytest.raises(GofileError) as corrupt:
        with journal:
            pass
    assert corrupt.value.code == "FILESYSTEM_ERROR"
    assert journal.conn is None
    # The store lock was released, so another journal can take it right away.
    with Journal(garbage) as other:
        assert other.read() is None

    # A database that cannot even be opened fails the same structured way.
    blocked = tmp_path / "blocked"
    (blocked / "state.sqlite3").mkdir(parents=True)
    unopenable = SQLiteJournal(blocked)
    with pytest.raises(GofileError) as refused:
        with unopenable:
            pass
    assert refused.value.code == "FILESYSTEM_ERROR"
    assert unopenable.conn is None


def test_sqlite_journal_reports_corrupt_metadata(tmp_path: Path) -> None:
    def journal_with(**meta: str) -> Path:
        directory = tmp_path / f"j{abs(hash(tuple(sorted(meta.items()))))}"
        directory.mkdir()
        _write_meta(directory / "state.sqlite3", **meta)
        return directory

    for bad_version in ("abc", "1.5"):
        directory = journal_with(version=bad_version, binding="b", inflight="null")
        with SQLiteJournal(directory) as journal:
            with pytest.raises(GofileError) as caught:
                journal.read()
            assert caught.value.code == "INVALID_INPUT"
    unsupported = journal_with(version="2", binding="b", inflight="null")
    with SQLiteJournal(unsupported) as journal:
        with pytest.raises(GofileError, match="unsupported"):
            journal.read()

    for bad_inflight in ("{bad", "[" * 100_000):
        directory = journal_with(version="1", binding="b", inflight=bad_inflight)
        with SQLiteJournal(directory) as journal:
            with pytest.raises(GofileError, match="corrupt"):
                journal.read()
        with pytest.raises(GofileError, match="corrupt"):
            _read_sqlite_snapshot(directory / "state.sqlite3")
        with pytest.raises(GofileError, match="corrupt"):
            job_status(directory)

    valid = journal_with(version="1", binding="b", inflight="null")
    snapshot_path = valid / "state.sqlite3"
    assert _read_sqlite_snapshot(snapshot_path)["version"] == 1
    # A symlinked journal is refused, and an absent file is reported, never a traceback.
    link = tmp_path / "link.sqlite3"
    link.symlink_to(snapshot_path)
    with pytest.raises(GofileError) as unsafe:
        _read_sqlite_snapshot(link)
    assert unsafe.value.code == "UNSAFE_PATH"
    with pytest.raises(GofileError, match="corrupt"):
        _read_sqlite_snapshot(tmp_path / "absent.sqlite3")


# --------------------------------------------------------------------------------------
# jobs/reconcile.py
# --------------------------------------------------------------------------------------


class _RecClient:
    deadline = 30.0

    def require_owner(self) -> None:
        return None

    def info(self, code: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
        return {
            "data": {
                "type": "folder",
                "children": [{"id": "f1", "type": "file", "name": "a.bin", "size": 1, "md5": "aa"}],
            },
            "metadata": {"hasNextPage": False},
        }


def test_reconcile_sqlite_backup_includes_commits_held_in_the_wal(tmp_path: Path) -> None:
    job = tmp_path / "job"
    with SQLiteJournal(job) as journal:
        journal.write(
            {
                "version": 1,
                "binding": "b",
                "directories": {"": "rootid"},
                "files": {"a.bin": {"size": 1, "md5": "aa", "sha256": "bb", "state": "pending"}},
                "inflight": None,
            }
        )
    # Commit the uncertain marker through another connection with auto-checkpoint off:
    # it exists only in the WAL, so a plain file copy of the main database lacks it.
    writer = sqlite3.connect(job / "state.sqlite3")
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute(
        "UPDATE meta SET value = ? WHERE key = 'inflight'",
        (json.dumps({"kind": "upload", "path": "a.bin"}),),
    )
    writer.commit()
    try:
        stale_copy = tmp_path / "stale.sqlite3"
        shutil.copy2(job / "state.sqlite3", stale_copy)
        stale = sqlite3.connect(stale_copy)
        assert (
            json.loads(stale.execute("SELECT value FROM meta WHERE key='inflight'").fetchone()[0])
            is None
        )
        stale.close()

        result = reconcile_upload_job(_RecClient(), job, apply=True)
    finally:
        writer.close()
    assert result["applied"] is True
    assert result["actions"][0]["resolution"] == "confirmed_done"
    backup = Path(result["backup"])
    assert backup.parent == job and backup.name.startswith("state.sqlite3.bak.")
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    saved = sqlite3.connect(backup)
    try:
        assert json.loads(
            saved.execute("SELECT value FROM meta WHERE key='inflight'").fetchone()[0]
        ) == {
            "kind": "upload",
            "path": "a.bin",
        }
        assert (
            saved.execute("SELECT state FROM files WHERE path='a.bin'").fetchone()[0] == "pending"
        )
    finally:
        saved.close()
    # The live journal is reconciled.
    assert job_status(job)["inflight"] is None
    assert job_status(job)["files"]["a.bin"]["state"] == "done"


def test_backup_sqlite_reports_failures(tmp_path: Path) -> None:
    class _Broken:
        def backup(self, target: Any) -> None:
            raise sqlite3.OperationalError("disk full")

    with pytest.raises(GofileError) as failed:
        _backup_sqlite(types.SimpleNamespace(conn=_Broken()), tmp_path / "bak.sqlite3")  # type: ignore[arg-type]
    assert failed.value.code == "FILESYSTEM_ERROR"
    with pytest.raises(GofileError) as closed:
        _backup_sqlite(types.SimpleNamespace(conn=None), tmp_path / "bak2.sqlite3")  # type: ignore[arg-type]
    assert closed.value.code == "INTERNAL_ERROR"
    # A failed backup leaves no empty file behind that could pass for a snapshot.
    assert not (tmp_path / "bak.sqlite3").exists()

    class _Unused:
        def backup(self, target: Any) -> None:
            raise AssertionError("backup must not run when the destination cannot be opened")

    with pytest.raises(GofileError) as unreachable:
        _backup_sqlite(
            types.SimpleNamespace(conn=_Unused()),  # type: ignore[arg-type]
            tmp_path / "missing" / "bak.sqlite3",
        )
    assert unreachable.value.code == "FILESYSTEM_ERROR"


def test_reconcile_json_backup_still_copies_the_snapshot(tmp_path: Path) -> None:
    job = tmp_path / "json_job"
    with Journal(job) as journal:
        journal.write(
            {
                "version": 1,
                "binding": "b",
                "directories": {"": "rootid"},
                "files": {"a.bin": {"size": 1, "md5": "aa", "sha256": "bb", "state": "pending"}},
                "inflight": {"kind": "upload", "path": "a.bin"},
            }
        )
    result = reconcile_upload_job(_RecClient(), job, apply=True)
    backup = Path(result["backup"])
    assert backup.name.startswith("state.part.json.bak.")
    assert json.loads(backup.read_text())["inflight"] == {"kind": "upload", "path": "a.bin"}
    assert os.path.isfile(job / "state.part.json")


def test_reconcile_rejects_malformed_state_maps(tmp_path: Path) -> None:
    for label, directories, files in (
        (
            "directories",
            ["rootid"],
            {"a.bin": {"size": 1, "md5": "aa", "sha256": "bb", "state": "pending"}},
        ),
        ("files", {"": "rootid"}, "a.bin"),
    ):
        job = tmp_path / label
        with Journal(job) as journal:
            journal.write(
                {
                    "version": 1,
                    "binding": "b",
                    "directories": directories,
                    "files": files,
                    "inflight": {"kind": "upload", "path": "a.bin"},
                }
            )
        with pytest.raises(GofileError) as caught:
            reconcile_upload_job(_RecClient(), job, apply=True)
        assert caught.value.code == "SCHEMA_ERROR"
        # Nothing was applied: the malformed journal is left exactly as it was.
        assert job_status(job)["inflight"] == {"kind": "upload", "path": "a.bin"}
