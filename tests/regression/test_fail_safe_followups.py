"""N-12 audit round: the N-10 fail-safe follow-ups (hash cache, limiter, MCP, control plane, jobs)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sqlite3
import stat
import threading
import time
from pathlib import Path
from typing import Any, Optional

import pytest

from gofile_tool import controlplane
from gofile_tool.controlplane import AuditLog, ControlPlane
from gofile_tool.errors import GofileError, error_summary
from gofile_tool.filesystem.locks import lock_file
from gofile_tool.integrations.mcp import launcher
from gofile_tool.jobs import watcher
from gofile_tool.jobs.journal import Journal, SQLiteJournal, job_status, sqlite_readonly_uri
from gofile_tool.jobs.scheduler import Scheduler
from gofile_tool.transfers import sync
from gofile_tool.transfers.hash_cache import LocalHashCache
from gofile_tool.transfers.limiter import BandwidthLimiter
from tests.unit.transfers.test_transfer_engines import InMemoryGofileRepoClient

pytest.importorskip("mcp")

from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from gofile_tool.integrations.mcp import policy, server  # noqa: E402

SECRET_URL = "https://user:pw@store1.gofile.io:8443/download/direct/abc?sig=1"
SCRUBBED_URL = "https://store1.gofile.io:8443/…"

# --------------------------------------------------------------------------------------
# errors.error_summary
# --------------------------------------------------------------------------------------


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


# --------------------------------------------------------------------------------------
# jobs/scheduler.py
# --------------------------------------------------------------------------------------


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


# --------------------------------------------------------------------------------------
# jobs/watcher.py
# --------------------------------------------------------------------------------------


class _WatchClient:
    def require_owner(self) -> None:
        return None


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


# --------------------------------------------------------------------------------------
# transfers/limiter.py
# --------------------------------------------------------------------------------------


def test_limiter_counts_bytes_only_after_the_pacing_wait_completes() -> None:
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    progress: list[tuple[int, int]] = []
    limiter = BandwidthLimiter(
        1024,
        clock=lambda: clock[0],
        sleep=sleep,
        progress_callback=lambda amount, total: progress.append((amount, total)),
    )
    limiter.consume(1024, 1000)
    assert clock[0] == pytest.approx(1.0)
    assert progress == [(1024, 1024)] and limiter.transferred_bytes == 1024

    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GofileError) as cancelled:
        limiter.consume(512, 1000, cancel)
    assert cancelled.value.code == "CANCELLED"
    with pytest.raises(GofileError) as expired:
        limiter.consume(512, clock[0])
    assert expired.value.code == "DEADLINE"
    # Neither failed wait left progress claiming bytes the caller will discard.
    assert progress == [(1024, 1024)] and limiter.transferred_bytes == 1024

    unlimited: list[tuple[int, int]] = []
    limiter_zero = BandwidthLimiter(
        0, progress_callback=lambda amount, total: unlimited.append((amount, total))
    )
    limiter_zero.consume(10, 0)
    assert unlimited == [(10, 10)] and limiter_zero.transferred_bytes == 10


# --------------------------------------------------------------------------------------
# transfers/hash_cache.py
# --------------------------------------------------------------------------------------


def test_hash_cache_rejects_a_symlinked_database(tmp_path: Path) -> None:
    target = tmp_path / "real.db"
    link = tmp_path / "link.db"
    link.symlink_to(target)
    with pytest.raises(GofileError) as caught:
        LocalHashCache(link)
    assert caught.value.code == "UNSAFE_PATH"
    assert not target.exists()


def test_hash_cache_skips_vanished_files_and_prunes_their_rows(tmp_path: Path) -> None:
    src = tmp_path / "tree"
    src.mkdir()
    (src / "a.txt").write_bytes(b"alpha")
    (src / "b.txt").write_bytes(b"bravo")
    cache = LocalHashCache(tmp_path / "hc" / "hashes.sqlite3")
    files = [{"path": "a.txt"}, {"path": "b.txt"}]
    end = time.monotonic() + 30
    resolved, stats = cache.hash_tree(src, files, end, lambda e: 30.0)
    assert sorted(resolved) == ["a.txt", "b.txt"]
    assert stats == {"cache_hits": 0, "cache_misses": 2, "vanished": 0, "pruned": 0}

    (src / "b.txt").unlink()
    resolved2, stats2 = cache.hash_tree(src, files, end, lambda e: 30.0)
    assert resolved2 == {"a.txt": resolved["a.txt"]}
    assert stats2 == {"cache_hits": 1, "cache_misses": 0, "vanished": 1, "pruned": 1}
    assert cache.prune_vanished(src) == 0

    # `prune=False` keeps the stale row until an explicit prune.
    (src / "b.txt").write_bytes(b"bravo")
    _, stats3 = cache.hash_tree(src, files, end, lambda e: 30.0, prune=False)
    assert stats3 == {"cache_hits": 1, "cache_misses": 1, "vanished": 0, "pruned": 0}
    (src / "b.txt").unlink()
    _, stats4 = cache.hash_tree(src, files, end, lambda e: 30.0, prune=False)
    assert stats4["vanished"] == 1 and stats4["pruned"] == 0
    assert cache.prune_vanished(src) == 1

    # A symlink is an unsafe path, not a vanished file: it still fails the run.
    (src / "link.txt").symlink_to(src / "a.txt")
    with pytest.raises(GofileError) as caught:
        cache.hash_tree(src, [{"path": "link.txt"}], end, lambda e: 30.0)
    assert caught.value.code == "UNSAFE_PATH"


def test_hash_cache_reports_driver_failures_as_gofile_errors(tmp_path: Path) -> None:
    db_path = tmp_path / "hashes.sqlite3"
    cache = LocalHashCache(db_path)
    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute("DROP TABLE file_hashes")
    entry = ("a.txt", tmp_path.stat(), {"md5": "0", "sha256": "0"})
    for call in (
        lambda: cache.lookup("a.txt", tmp_path.stat()),
        lambda: cache.store_many([entry]),
        lambda: cache.prune_missing(["a.txt"]),
        lambda: cache.prune_vanished(tmp_path),
    ):
        with pytest.raises(GofileError) as caught:
            call()
        assert caught.value.code == "FILESYSTEM_ERROR"
        assert "Hash cache failure" in str(caught.value)


# --------------------------------------------------------------------------------------
# transfers/sync.py
# --------------------------------------------------------------------------------------


_REAL_PLAN = sync.plan_upload


def _vanishing_plan(monkeypatch: pytest.MonkeyPatch, victim: Path) -> None:
    def plan(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = _REAL_PLAN(*args, **kwargs)
        victim.unlink()
        return result

    monkeypatch.setattr(sync, "plan_upload", plan)


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"workers": 1},
        {"hash_cache": "hc.db"},
    ],
    ids=["parallel-hashes", "serial-hashes", "hash-cache"],
)
def test_sync_push_skips_a_file_that_vanished_after_planning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kwargs: dict[str, Any]
) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_bytes(b"alpha")
    (src / "keep.txt").write_bytes(b"same")
    client = InMemoryGofileRepoClient()
    options = dict(kwargs)
    if "hash_cache" in options:
        options["hash_cache"] = str(tmp_path / options["hash_cache"])
    assert sync.sync_push(client, src, "root1", **options)["uploaded"] == 2

    _vanishing_plan(monkeypatch, src / "a.txt")
    dry = sync.sync_push(client, src, "root1", dry_run=True, mirror=True, **options)
    assert dry["vanished"] == ["a.txt"] and dry["planned_uploads"] == []
    assert dry["orphan_files"] == [] and dry["planned_remote_deletes"] == 0

    (src / "a.txt").write_bytes(b"alpha")
    _vanishing_plan(monkeypatch, src / "a.txt")
    result = sync.sync_push(client, src, "root1", mirror=True, **options)
    assert result["vanished"] == ["a.txt"]
    assert result["uploaded"] == 0 and result["skipped"] == 1 and result["deleted_remote"] == 0
    if "hash_cache" in options:
        # The dry run already pruned the row of the file that vanished there.
        assert dry["hash_cache"] == {
            "cache_hits": 1,
            "cache_misses": 0,
            "vanished": 1,
            "pruned": 1,
        }
        assert result["hash_cache"] == {
            "cache_hits": 1,
            "cache_misses": 0,
            "vanished": 1,
            "pruned": 0,
        }
    # The remote object of the vanished file is kept for the next run.
    assert sorted(str(f["name"]) for f in client.walk("root1")) == ["a.txt", "keep.txt"]

    # A single-file directory takes the serial path of the hash pool. `a.txt` is already
    # gone (the patched planner unlinked it); drop the other file and add one of its own.
    monkeypatch.undo()
    (src / "keep.txt").unlink()
    (src / "solo.txt").write_bytes(b"solo")
    _vanishing_plan(monkeypatch, src / "solo.txt")
    solo = sync.sync_push(client, src, "root1", mirror=True, **options)
    assert solo["vanished"] == ["solo.txt"] and solo["uploaded"] == 0


def test_sync_push_still_fails_when_a_planned_path_is_not_a_regular_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a vanished path is tolerated; any other unsafe source still fails the push."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_bytes(b"alpha")
    client = InMemoryGofileRepoClient()

    def plan(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = _REAL_PLAN(*args, **kwargs)
        # The path still exists after planning, but it is no longer a regular file.
        (src / "a.txt").unlink()
        (src / "a.txt").mkdir()
        return result

    monkeypatch.setattr(sync, "plan_upload", plan)
    with pytest.raises(GofileError) as caught:
        sync.sync_push(client, src, "root1")
    assert caught.value.code == "INVALID_INPUT"


def test_audit_append_rejects_details_that_cannot_be_serialized(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    with pytest.raises(GofileError) as caught:
        log.append("alice", "upload", target={"set"})
    assert caught.value.code == "INVALID_INPUT"
    assert not (tmp_path / "audit.jsonl").exists()


# --------------------------------------------------------------------------------------
# jobs/journal.py
# --------------------------------------------------------------------------------------


def test_json_journal_rejects_state_that_cannot_be_serialized(tmp_path: Path) -> None:
    with Journal(tmp_path / "job") as journal:
        cyclic: dict[str, Any] = {}
        cyclic["self"] = cyclic
        for bad in (object(), cyclic):
            with pytest.raises(GofileError) as caught:
                journal.write(bad)
            assert caught.value.code == "INVALID_INPUT"
            assert "JSON-serializable" in str(caught.value)
        journal.write({"version": 1})
        assert journal.read() == {"version": 1}


def test_sqlite_journal_rejects_malformed_state_and_reports_driver_failures(
    tmp_path: Path,
) -> None:
    good: dict[str, Any] = {
        "version": 1,
        "binding": "b",
        "directories": {},
        "files": {},
        "inflight": None,
    }
    with SQLiteJournal(tmp_path / "job") as journal:
        journal.write(good)
        for bad in (
            {"version": 1, "binding": "b", "files": {}},
            {**good, "files": {"a": "not-a-map"}},
            {**good, "files": {"a": {"state": "pending", "size": "big"}}},
            {**good, "files": {"a": {"state": "pending", "size": None}}},
            {**good, "files": {"a": {"size": 1}}},
            {**good, "inflight": object()},
        ):
            with pytest.raises(GofileError) as caught:
                journal.write(bad)
            assert caught.value.code == "INVALID_INPUT"
            assert "malformed" in str(caught.value)
        for bad in ({**good, "files": []}, {**good, "directories": []}):
            with pytest.raises(GofileError) as caught:
                journal.write(bad)
            assert caught.value.code == "SCHEMA_ERROR"
        for call in (
            lambda: journal.mark_inflight(object()),
            lambda: journal.mark_directory("d", "f", object()),
            lambda: journal.mark_file_done("a", "id", object()),
        ):
            with pytest.raises(GofileError) as caught:
                call()
            assert caught.value.code == "INVALID_INPUT"
            assert "inflight marker" in str(caught.value)
        assert journal.read() == {**good, "backend": "sqlite"}

        assert journal.conn is not None
        journal.conn.execute("DROP TABLE files")
        with_file = {
            **good,
            "files": {"a.txt": {"sha256": "s", "md5": "m", "size": 1, "state": "done", "id": "f1"}},
        }
        for call in (
            journal.read,
            lambda: journal.write(with_file),
            lambda: journal.mark_file_done("a", "id"),
        ):
            with pytest.raises(GofileError) as caught:
                call()
            assert caught.value.code == "FILESYSTEM_ERROR"
        journal.conn.execute("DROP TABLE meta")
        for call in (
            lambda: journal.mark_inflight(None),
            lambda: journal.mark_directory("d", "f"),
        ):
            with pytest.raises(GofileError) as caught:
                call()
            assert caught.value.code == "FILESYSTEM_ERROR"


def test_sqlite_journal_paths_with_uri_metacharacters(tmp_path: Path) -> None:
    job = tmp_path / "odd #1?x%41 dir"
    job.mkdir()
    with SQLiteJournal(job) as journal:
        journal.write(
            {
                "version": 1,
                "binding": "b",
                "directories": {},
                "files": {
                    "a.txt": {"sha256": "s", "md5": "m", "size": 1, "state": "done", "id": "f1"}
                },
                "inflight": None,
            }
        )
    assert sqlite_readonly_uri(job / "state.sqlite3").endswith("?mode=ro")
    assert "%23" in sqlite_readonly_uri(job / "state.sqlite3")
    snapshot = job_status(job)
    assert snapshot["files"]["a.txt"]["id"] == "f1"
    assert policy.journal_summary(job) == {
        "version": 1,
        "total": 1,
        "completed": 1,
        "pending": 0,
        "uncertain_mutation": False,
    }


# --------------------------------------------------------------------------------------
# controlplane/__init__.py
# --------------------------------------------------------------------------------------


def test_audit_append_continues_the_chain_across_instances(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    first = AuditLog(path)
    second = AuditLog(path)
    first.append("alice", "one")
    second.append("bob", "two")
    first.append("alice", "three")
    assert AuditLog(path).verify() == {"ok": True, "records": 3, "head": first._last_hash}
    assert [record["actor"] for record in first.tail(10)] == ["alice", "bob", "alice"]


def test_audit_append_reads_the_head_from_a_long_log(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    for index in range(400):
        log.append("alice", "run", index=index, pad="x" * 200)
    assert path.stat().st_size > controlplane._TAIL_WINDOW
    record = AuditLog(path).append("bob", "after")
    assert record["prev"] == log._last_hash
    assert log.verify()["records"] == 401


def test_audit_append_refuses_a_torn_or_malformed_tail(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.append("alice", "one")
    good = path.read_text(encoding="utf-8")
    for broken in (good + '{"ts": 1, "act', good + "{bad}\n", good + "[1, 2]\n"):
        path.write_text(broken, encoding="utf-8")
        with pytest.raises(GofileError) as caught:
            log.append("bob", "two")
        assert caught.value.code == "SCHEMA_ERROR"
    path.write_text("\n\n", encoding="utf-8")
    assert log.append("bob", "two")["prev"] == "0" * 64
    assert log.verify()["records"] == 1


def test_audit_append_waits_for_a_busy_writer_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    holder = os.open(log.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        lock_file(holder)
        monkeypatch.setattr(controlplane, "_LOCK_TIMEOUT", 0.05)
        with pytest.raises(GofileError) as caught:
            log.append("alice", "one")
        assert caught.value.code == "BUSY"
        assert not path.exists()
    finally:
        os.close(holder)
    assert log.append("alice", "one")["actor"] == "alice"


def test_audit_append_retries_until_the_lock_is_released(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    holder = os.open(log.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    lock_file(holder)

    def release() -> None:
        time.sleep(0.05)
        os.close(holder)

    thread = threading.Thread(target=release)
    thread.start()
    try:
        record = log.append("alice", "one")
    finally:
        thread.join()
    assert record["actor"] == "alice" and log.verify()["ok"]


def test_controlplane_principals_survive_a_new_process(tmp_path: Path) -> None:
    audit = tmp_path / "cp.jsonl"
    created = ControlPlane(audit).add_principal("alice", "operator")
    # A second instance (a new CLI process) sees the principal and refuses a duplicate.
    second = ControlPlane(audit)
    with pytest.raises(GofileError) as collision:
        second.add_principal("alice", "viewer")
    assert collision.value.code == "COLLISION"
    principal = second.authenticate(created["token"])
    assert principal.subject == "alice" and principal.role == "operator"
    assert second.run(created["token"], "run:backup", "backup.run")["ok"] is True
    for bad in ("wrong", None):
        with pytest.raises(GofileError) as denied:
            second.authenticate(bad)  # type: ignore[arg-type]
        assert denied.value.code == "AUTH_REQUIRED"
    store = audit.with_suffix(".principals.json")
    assert stat.S_IMODE(store.stat().st_mode) == 0o600
    assert created["token"] not in store.read_text(encoding="utf-8")
    assert second.audit.verify()["records"] == 2


def test_controlplane_rejects_an_unusable_principal_store(tmp_path: Path) -> None:
    audit = tmp_path / "cp.jsonl"
    store = tmp_path / "principals.json"
    plane = ControlPlane(audit, store)
    digest = "0" * 64
    store.write_text(
        json.dumps(
            {
                "version": 1,
                "principals": [{"subject": "a", "role": "viewer", "token_sha256": digest}],
            }
        ),
        encoding="utf-8",
    )
    assert sorted(plane._read_store()) == ["a"]
    for bad in (
        "{not json",
        "[]",
        '{"principals": {}}',
        '{"principals": ["x"]}',
        json.dumps({"principals": [{"subject": "", "role": "viewer", "token_sha256": digest}]}),
        json.dumps({"principals": [{"subject": "a", "role": ["viewer"], "token_sha256": digest}]}),
        json.dumps({"principals": [{"subject": "a", "role": "root", "token_sha256": digest}]}),
        json.dumps({"principals": [{"subject": "a", "role": "viewer", "token_sha256": "xyz"}]}),
    ):
        store.write_text(bad, encoding="utf-8")
        with pytest.raises(GofileError) as caught:
            plane.add_principal("b", "viewer")
        assert caught.value.code == "SCHEMA_ERROR"

    link = tmp_path / "link.json"
    link.symlink_to(store)
    with pytest.raises(GofileError) as unsafe:
        ControlPlane(audit, link).add_principal("b", "viewer")
    assert unsafe.value.code == "UNSAFE_PATH"
    (tmp_path / "dir.json").mkdir()
    with pytest.raises(GofileError) as unreadable:
        ControlPlane(audit, tmp_path / "dir.json").add_principal("b", "viewer")
    assert unreadable.value.code == "SCHEMA_ERROR"


def test_controlplane_store_write_failures_are_cleaned_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise OSError("no space left on device")

    # The scratch file is created, written and fsynced before the atomic rename.
    monkeypatch.setattr(controlplane.os, "fsync", boom)
    with pytest.raises(GofileError) as no_fsync:
        ControlPlane(tmp_path / "fsync.jsonl").add_principal("alice", "viewer")
    assert no_fsync.value.code == "FILESYSTEM_ERROR"
    assert not (tmp_path / "fsync.jsonl.principals.json").exists()

    store_dir = tmp_path / "store"
    plane = ControlPlane(tmp_path / "cp.jsonl", store_dir / "principals.json")

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise OSError("no space left on device")

    monkeypatch.setattr(controlplane.tempfile, "mkstemp", boom)
    with pytest.raises(GofileError) as no_space:
        plane.add_principal("alice", "viewer")
    assert no_space.value.code == "FILESYSTEM_ERROR"

    monkeypatch.setattr(controlplane.os, "replace", boom)
    with pytest.raises(GofileError) as no_replace:
        plane.add_principal("alice", "viewer")
    assert no_replace.value.code == "FILESYSTEM_ERROR"
    # Only the lock sidecar remains: the temp file was removed.
    assert [path.name for path in store_dir.iterdir()] == ["principals.json.lock"]

    # A lock file that cannot be created is an operator-visible filesystem error.
    blocked = tmp_path / "blocked"
    blocked.write_text("a file, not a directory", encoding="utf-8")
    with pytest.raises(GofileError) as no_lock:
        ControlPlane(tmp_path / "cp.jsonl", blocked / "principals.json").add_principal(
            "alice", "viewer"
        )
    assert no_lock.value.code == "FILESYSTEM_ERROR"


# --------------------------------------------------------------------------------------
# integrations/mcp/server.py
# --------------------------------------------------------------------------------------


class _TrackedClient:
    """Records construction and `close` calls; `info`/`walk` answer without network."""

    instances: list[_TrackedClient] = []
    close_fails = False

    def __init__(self, **kwargs: Any) -> None:
        self.closed = 0
        self.close_fails = _TrackedClient.close_fails
        _TrackedClient.instances.append(self)

    def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return {"data": {"id": code, "name": "safe", "type": "file", "size": 1}}

    def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
        return []

    def close(self) -> None:
        self.closed += 1
        if self.close_fails:
            raise RuntimeError("close failed")


class _BareClient:
    """A double without `close`, as older test factories provide."""

    def __init__(self, **kwargs: Any) -> None:
        return None

    def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return {"data": {"id": code, "name": "safe", "type": "file"}}


def _mcp_server(tmp_path: Path, client_factory: Any = _TrackedClient, **kwargs: Any) -> Any:
    return server.create_server(
        tmp_path, allow_network=True, token="tok", client_factory=client_factory, **kwargs
    )


def test_mcp_closes_each_client_when_the_call_ends(tmp_path: Path) -> None:
    _TrackedClient.instances.clear()
    _TrackedClient.close_fails = False
    mcp = _mcp_server(tmp_path, allow_account=True)

    async def exercise() -> None:
        ok = await mcp.call_tool("gofile_info", {"content": "fixture"})
        assert ok.structured_content["ok"] is True
        # `compute_quota` fails on this double; the client must still be closed.
        failed = await mcp.call_tool("gofile_quota", {})
        assert failed.is_error

    asyncio.run(exercise())
    assert len(_TrackedClient.instances) == 2
    assert [client.closed for client in _TrackedClient.instances] == [1, 1]

    # A failing `close` never turns a successful tool call into an error.
    _TrackedClient.instances.clear()
    _TrackedClient.close_fails = True
    try:
        ok = asyncio.run(_mcp_server(tmp_path).call_tool("gofile_info", {"content": "fixture"}))
    finally:
        _TrackedClient.close_fails = False
    assert ok.structured_content["ok"] is True
    assert [client.closed for client in _TrackedClient.instances] == [1]

    # A factory product without `close` is accepted.
    bare = asyncio.run(
        _mcp_server(tmp_path, client_factory=_BareClient).call_tool(
            "gofile_info", {"content": "fixture"}
        )
    )
    assert bare.structured_content["ok"] is True


def test_mcp_repo_snapshots_takes_the_key_from_the_server_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Optional[str]] = []

    def fake_repo_snapshots(
        client: Any, folder_id: str, *, passphrase: Optional[str] = None
    ) -> dict[str, Any]:
        calls.append(passphrase)
        return {"ok": True, "folder_id": folder_id, "count": 0, "snapshots": []}

    monkeypatch.setattr(server, "repo_snapshots", fake_repo_snapshots)
    monkeypatch.setenv("GFT_REPO_KEY", "  correct horse  ")
    monkeypatch.setenv("GFT_REPO_KEY_BLANK", "   ")
    mcp = _mcp_server(tmp_path, allow_repo=True)

    async def exercise() -> None:
        plain = await mcp.call_tool("gofile_repo_snapshots", {"folder_id": "fixture"})
        assert plain.structured_content["data"]["ok"] is True
        keyed = await mcp.call_tool(
            "gofile_repo_snapshots", {"folder_id": "fixture", "key_env": "GFT_REPO_KEY"}
        )
        assert keyed.structured_content["data"]["ok"] is True
        for missing in ("GFT_REPO_KEY_MISSING", "GFT_REPO_KEY_BLANK"):
            failed = await mcp.call_tool(
                "gofile_repo_snapshots", {"folder_id": "fixture", "key_env": missing}
            )
            assert failed.is_error
            assert failed.structured_content["error"]["code"] == "INVALID_INPUT"
        # A name that is not an environment variable name is refused by the argument schema.
        with pytest.raises(ToolError, match="pattern"):
            await mcp.call_tool(
                "gofile_repo_snapshots", {"folder_id": "fixture", "key_env": "bad name"}
            )

    asyncio.run(exercise())
    assert calls == [None, "correct horse"]


# --------------------------------------------------------------------------------------
# integrations/mcp/launcher.py
# --------------------------------------------------------------------------------------


def test_launcher_http_policy_is_explicit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    captured: dict[str, Any] = {}

    class Fake:
        def run(self, *, transport: str, **kwargs: Any) -> None:
            captured.update(transport=transport, **kwargs)

    monkeypatch.setattr(server, "create_server", lambda *a, **kw: Fake())
    # The bind preflight has its own tests; this one only checks the policy that is passed on.
    monkeypatch.setattr(launcher, "_preflight_bind", lambda host, port: None)
    root = tmp_path / "read"
    root.mkdir()
    base = ["--read-root", str(root)]

    # HTTP-only flags are rejected on stdio instead of silently ignored.
    for flag in ("--host=0.0.0.0", "--port=9000", "--path=/x"):
        assert launcher.main([*base, flag]) == 2
        assert "require --transport streamable-http" in capsys.readouterr().err

    def policy() -> dict[str, Any]:
        return {key: value for key, value in captured.items() if key != "transport_security"}

    # The bind policy is passed explicitly, never left to SDK defaults.
    assert launcher.main([*base, "--transport", "streamable-http"]) == 0
    assert policy() == {
        "transport": "streamable-http",
        "host": "127.0.0.1",
        "port": 8000,
        "streamable_http_path": "/mcp",
    }
    assert capsys.readouterr().err == ""

    assert (
        launcher.main(
            [
                *base,
                "--transport",
                "streamable-http",
                "--host",
                "0.0.0.0",
                "--port",
                "9001",
                "--path",
                "/gft",
            ]
        )
        == 0
    )
    assert policy() == {
        "transport": "streamable-http",
        "host": "0.0.0.0",
        "port": 9001,
        "streamable_http_path": "/gft",
    }
    assert "bound to 0.0.0.0" in capsys.readouterr().err

    for flag in (
        "--host=",
        "--host=a b",
        "--host=a/b",
        "--host=127.0.0.1:8000",
        "--host=bad_host",
        "--host=a..b",
        "--host=-lead",
        "--host=http://example.com",
        "--host=" + "h" * 254,
        "--port=0",
        "--port=65536",
        "--path=mcp",
        "--path=/a b",
        "--path=/a?b",
        "--path=/a#b",
        "--path=/" + "p" * 256,
    ):
        assert launcher.main([*base, "--transport", "streamable-http", flag]) == 2
        assert "Invalid MCP policy" in capsys.readouterr().err

    assert [
        launcher._is_loopback(host)
        for host in ("localhost", "LOCALHOST", "127.0.0.1", "::1", "0.0.0.0", "example.com")
    ] == [True, True, True, True, False, False]
