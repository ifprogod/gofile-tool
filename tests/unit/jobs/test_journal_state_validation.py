"""Job journals reject unserializable or malformed state and report driver failures."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.integrations.mcp import policy
from gofile_tool.jobs.journal import Journal, SQLiteJournal, job_status, sqlite_readonly_uri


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


def test_json_journal_reports_whether_a_snapshot_exists(tmp_path: Path) -> None:
    with Journal(tmp_path / "job") as journal:
        assert journal.has_state() is False
        journal.write({"version": 1})
        assert journal.has_state() is True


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
