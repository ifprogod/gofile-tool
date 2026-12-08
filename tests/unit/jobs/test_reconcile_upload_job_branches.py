"""Reconcile upload job branches: empty journals, malformed inflight state, backups."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
from pathlib import Path
from typing import Any

import pytest

import gofile_tool.jobs.reconcile as reconcile_mod
from gofile_tool.errors import GofileError
from gofile_tool.jobs.journal import Journal, SQLiteJournal, job_status, open_journal
from gofile_tool.jobs.reconcile import reconcile_upload_job


def test_reconcile_upload_job_rejects_empty_and_missing_inflight_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # reconcile.py branches:
    class RecClient:
        deadline = 30.0

        def __init__(self, children: list[dict[str, Any]]) -> None:
            self._children = children

        def require_owner(self) -> None:
            return None

        def info(self, code: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
            return {
                "data": {"type": "folder", "children": list(self._children)},
                "metadata": {"hasNextPage": True},
            }

    rc = RecClient([])
    with pytest.raises(GofileError):
        reconcile_upload_job(rc, None)
    with pytest.raises(GofileError):
        reconcile_upload_job(rc, tmp_path / "no_such_dir")
    empty_j = tmp_path / "empty_j"
    empty_j.mkdir()
    with pytest.raises(GofileError):
        reconcile_upload_job(rc, empty_j)

    # No inflight:
    j_no_inf = tmp_path / "j_no_inf"
    with open_journal(j_no_inf, backend="json") as j:
        j.write(
            {"version": 1, "binding": "b", "directories": {"": "r"}, "files": {}, "inflight": None}
        )
    assert reconcile_upload_job(rc, j_no_inf)["reason"] == "No inflight mutations present"


def test_reconcile_upload_job_malformed_inflight_and_backup_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # reconcile.py branches:
    class RecClient:
        deadline = 30.0

        def __init__(self, children: list[dict[str, Any]]) -> None:
            self._children = children

        def require_owner(self) -> None:
            return None

        def info(self, code: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
            return {
                "data": {"type": "folder", "children": list(self._children)},
                "metadata": {"hasNextPage": True},
            }

    rc = RecClient([])

    # Malformed entry / path / missing parent / missing file record / unknown kind:
    for bad_inf in (
        ["not-dict"],
        [{"kind": "upload", "path": ""}],
        [{"kind": "upload", "path": "unmapped/a.bin"}],
        [{"kind": "upload", "path": "ghost.bin"}],
        [{"kind": "bogus", "path": "a.bin"}],
    ):
        j_bad = tmp_path / f"j_bad_{abs(hash(str(bad_inf)))}"
        with open_journal(j_bad, backend="json") as j:
            j.write(
                {
                    "version": 1,
                    "binding": "b",
                    "directories": {"": "rootid"},
                    "files": {
                        "a.bin": {"size": 1, "md5": "aa", "sha256": "bb", "state": "pending"}
                    },
                    "inflight": bad_inf,
                }
            )
        with pytest.raises(GofileError):
            reconcile_upload_job(rc, j_bad)

    # Upload 0 matches (absent_reset_pending) + mkdir 1 match + mkdir 0 matches on JSON journal:
    j_mix = tmp_path / "j_mix"
    with open_journal(j_mix, backend="json") as j:
        j.write(
            {
                "version": 1,
                "binding": "b",
                "directories": {"": "rootid"},
                "files": {"a.bin": {"size": 1, "md5": "aa", "sha256": "bb", "state": "pending"}},
                "inflight": [
                    {"kind": "upload", "path": "a.bin"},
                    {"kind": "mkdir", "path": "sub1"},
                    {"kind": "mkdir", "path": "sub_absent"},
                ],
            }
        )
    monkeypatch.setattr(reconcile_mod, "MAX_RECONCILE_PAGES", 1)
    rc_mkdir = RecClient(
        [
            {"id": "sub1id", "type": "folder", "name": "sub1"},
            {"id": "sub1id", "type": "folder", "name": "sub1"},  # duplicate seen id skipped
        ]
    )
    dry = reconcile_upload_job(rc_mkdir, j_mix, apply=False)
    assert "backup" not in dry
    applied = reconcile_upload_job(rc_mkdir, j_mix, apply=True)
    assert applied["backup"].endswith(".bak." + applied["backup"].rsplit(".", 1)[-1])

    # Ambiguous >1 file matches & >1 folder matches:
    for inf_entry, kids in (
        (
            [{"kind": "upload", "path": "a.bin"}],
            [
                {"id": "f1", "type": "file", "name": "a.bin", "size": 1, "md5": "aa"},
                {"id": "f2", "type": "file", "name": "a.bin", "size": 1, "md5": "aa"},
            ],
        ),
        (
            [{"kind": "mkdir", "path": "dupdir"}],
            [
                {"id": "d1", "type": "folder", "name": "dupdir"},
                {"id": "d2", "type": "folder", "name": "dupdir"},
            ],
        ),
    ):
        j_amb = tmp_path / f"j_amb_{inf_entry[0]['kind']}"
        with open_journal(j_amb, backend="json") as j:
            j.write(
                {
                    "version": 1,
                    "binding": "b",
                    "directories": {"": "rootid"},
                    "files": {
                        "a.bin": {"size": 1, "md5": "aa", "sha256": "bb", "state": "pending"}
                    },
                    "inflight": inf_entry,
                }
            )
        with pytest.raises(GofileError) as amb_err:
            reconcile_upload_job(RecClient(kids), j_amb)
        assert amb_err.value.code == "PARTIAL_FAILURE"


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
