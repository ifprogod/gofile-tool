"""SQLite journal branches: closed stores, pending files, bad version, corrupt database."""

from __future__ import annotations

import sqlite3
import types
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs.journal import (
    Journal,
    SQLiteJournal,
    _read_sqlite_snapshot,
    job_status,
    open_journal,
)
from gofile_tool.jobs.reconcile import _backup_sqlite


def test_sqlite_journal_rejects_bad_state_and_reports_pending_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # journal.py branches:
    with pytest.raises(GofileError):
        open_journal(tmp_path / "j1", backend="bogus")
    sj = SQLiteJournal(tmp_path / "j_closed")
    with pytest.raises(GofileError):
        sj._db()
    # __exit__ when conn is None:
    sj.store.__enter__()
    sj.__exit__(None, None, None)

    with SQLiteJournal(tmp_path / "j_pending") as jpen:
        jpen.write(
            {
                "version": 1,
                "binding": "b",
                "directories": {"": "root"},
                "files": {"a.txt": {"sha256": "s", "md5": "m", "size": 1, "state": "pending"}},
                "inflight": None,
            }
        )
    snap = _read_sqlite_snapshot(tmp_path / "j_pending" / "state.sqlite3")
    assert "id" not in snap["files"]["a.txt"]

    # Bad version in sqlite snapshot:
    bad_ver_db = tmp_path / "bad_ver.sqlite3"
    conn = sqlite3.connect(bad_ver_db)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT INTO meta VALUES ('version', '99')")
    conn.commit()
    conn.close()
    with pytest.raises(GofileError):
        _read_sqlite_snapshot(bad_ver_db)

    # Corrupt sqlite file:
    corrupt_db = tmp_path / "corrupt.sqlite3"
    corrupt_db.write_bytes(b"not a sqlite file at all")
    with pytest.raises(GofileError):
        _read_sqlite_snapshot(corrupt_db)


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
