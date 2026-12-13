"""SQLite journal: parallel uploads, reconcile, and isolated parallel queue drain."""

import hashlib
import threading
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import Gofile, GofileError
from gofile_tool.jobs.download_queue import DownloadQueue
from gofile_tool.jobs.journal import SQLiteJournal, job_status, open_journal
from gofile_tool.jobs.reconcile import reconcile_upload_job


def test_sqlite_journal_parallel_upload_and_reconcile(tmp_path: Path) -> None:
    src = tmp_path / "tree"
    (src / "sub1").mkdir(parents=True)
    (src / "sub2").mkdir(parents=True)
    (src / "sub1" / "a.txt").write_bytes(b"hello-a")
    (src / "sub2" / "b.txt").write_bytes(b"hello-b")
    job = tmp_path / "job_sqlite"

    folders: dict[str, dict[str, Any]] = {
        "root001": {"id": "root001", "type": "folder", "name": "root", "children": {}}
    }
    files_db: dict[str, dict[str, Any]] = {}
    counter = [0]
    lock = threading.Lock()

    client = Gofile(token="owner-tok", auth_mode="api")

    def fake_request(method: str, path: str, **kw: Any) -> dict[str, Any]:
        assert path == "/contents/createFolder"
        body = kw["json"]
        with lock:
            counter[0] += 1
            fid = f"dir{counter[0]:04d}"
            folder_obj = {
                "id": fid,
                "type": "folder",
                "name": body["folderName"],
                "children": {},
            }
            folders[fid] = folder_obj
            folders[body["parentFolderId"]]["children"][fid] = folder_obj
            return {"status": "ok", "data": {"id": fid}}

    def fake_upload(p: Path, *, folder_id: str, **kw: Any) -> dict[str, Any]:
        raw = Path(p).read_bytes()
        md5 = hashlib.md5(raw, usedforsecurity=False).hexdigest()
        sha = hashlib.sha256(raw).hexdigest()
        with lock:
            counter[0] += 1
            fid = f"fil{counter[0]:04d}"
            fobj = {
                "id": fid,
                "type": "file",
                "name": Path(p).name,
                "size": len(raw),
                "md5": md5,
                "canAccess": True,
                "isFrozen": False,
            }
            files_db[fid] = fobj
            folders[folder_id]["children"][fid] = fobj
            return {
                "ok": True,
                "file_id": fid,
                "size": len(raw),
                "md5": md5,
                "sha256": sha,
                "verified_remote": True,
            }

    def fake_info(code: str, **kw: Any) -> dict[str, Any]:
        if code in folders:
            return {"status": "ok", "data": folders[code], "metadata": {"hasNextPage": False}}
        return {"status": "ok", "data": files_db[code]}

    client.request = fake_request  # type: ignore[method-assign]
    client.upload = fake_upload  # type: ignore[method-assign]
    client.info = fake_info  # type: ignore[method-assign]

    res = client.upload_tree(src, "root001", job, workers=4, journal_backend="sqlite")
    assert res["failed"] == 0 and res["completed"] == 2
    assert (job / "state.sqlite3").is_file()
    snap = job_status(job)
    assert snap["files"]["sub1/a.txt"]["state"] == "done"

    # Simulate a crash with an inflight upload record that landed on the remote.
    with open_journal(job, backend="sqlite") as j:
        assert isinstance(j, SQLiteJournal)
        st = j.read()
        assert st is not None
        st["files"]["sub2/b.txt"] = {**st["files"]["sub2/b.txt"], "state": "pending"}
        st["files"]["sub2/b.txt"].pop("id", None)
        st["inflight"] = {"kind": "upload", "path": "sub2/b.txt"}
        j.write(st)

    # Without reconcile, resume refuses replay
    with pytest.raises(GofileError) as exc_info:
        client.upload_tree(src, "root001", job, resume=True, journal_backend="sqlite")
    assert exc_info.value.code == "PARTIAL_FAILURE"

    # Reconcile inspects the remote folder, matches (name, size, md5), and promotes to done.
    rec = reconcile_upload_job(client, job, apply=True)
    assert rec["reconciled"] is True and rec["applied"] is True
    assert rec["actions"][0]["path"] == "sub2/b.txt"
    assert rec["actions"][0]["resolution"] == "confirmed_done"

    # Resume succeeds with zero duplicate uploads.
    before_count = counter[0]
    res_ok = client.upload_tree(src, "root001", job, resume=True, journal_backend="sqlite")
    assert res_ok["failed"] == 0 and res_ok["completed"] == 2
    assert counter[0] == before_count


def test_sqlite_reconcile_reads_only_the_inflight_rows(tmp_path: Path) -> None:
    job = tmp_path / "job_partial"
    client = Gofile(token="owner-tok", auth_mode="api")
    with SQLiteJournal(job) as journal:
        journal.write(
            {
                "version": 1,
                "binding": "b",
                "directories": {"": "root001"},
                "files": {
                    "a.txt": {"sha256": "s", "md5": "m", "size": 1, "state": "done", "id": "f1"},
                    "b.txt": {"sha256": "s", "md5": "m", "size": 1, "state": "pending"},
                },
                "inflight": None,
            }
        )
    # No inflight marker: the ledger rows are never read.
    quiet = reconcile_upload_job(client, job)
    assert quiet == {
        "reconciled": True,
        "applied": False,
        "actions": [],
        "reason": "No inflight mutations present",
    }

    # Malformed markers are not looked up; the first one still fails the run.
    with SQLiteJournal(job) as journal:
        journal.mark_inflight(["garbage", {"kind": "upload", "path": "b.txt"}])
    with pytest.raises(GofileError, match="Malformed inflight record"):
        reconcile_upload_job(client, job)
    with SQLiteJournal(job) as journal:
        journal.mark_inflight([{"kind": "upload", "path": 5}])
    with pytest.raises(GofileError, match="Malformed inflight path"):
        reconcile_upload_job(client, job)

    # Only the rows the marker names are read: a path the journal does not know is still reported.
    client.info = lambda code, **kw: {  # type: ignore[method-assign]
        "data": {"children": {}},
        "metadata": {"hasNextPage": False},
    }
    with SQLiteJournal(job) as journal:
        journal.mark_inflight({"kind": "upload", "path": "ghost.txt"})
    with pytest.raises(GofileError, match="Missing file record for 'ghost.txt'"):
        reconcile_upload_job(client, job)


def test_parallel_queue_drain_isolates_jobs(tmp_path: Path) -> None:
    qdir = tmp_path / "pqueue"
    out_dir = tmp_path / "pout"
    out_dir.mkdir()
    dq = DownloadQueue(qdir)
    for idx in range(4):
        dq.add(f"CODE{idx}", str(out_dir), workers=2)

    class ConcurrentFakeClient:
        token = "owner-queue-tok"
        cancel_event = None

        def download(self, code: str, outdir: str, **kw: Any) -> list[dict[str, Any]]:
            return [{"file": f"{code}.bin", "ok": True}]

    summary = dq.drain(ConcurrentFakeClient(), jobs=4)
    assert summary["total"] == 4 and summary["completed"] == 4 and summary["failed"] == 0
