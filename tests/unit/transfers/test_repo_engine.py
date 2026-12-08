"""Repo engine: remote helpers, pagination, snapshots, backup/restore failures, chunk checks."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import repo
from tests.support.repo_client import FakeResp, InMemoryGofileRepoClient


class _Rendezvous:
    """Release every waiter once `parties` threads have arrived (deterministic races)."""

    def __init__(self, parties: int = 2, timeout: float = 10.0) -> None:
        self._cv = threading.Condition()
        self._parties = parties
        self._timeout = timeout
        self._arrived = 0

    def wait(self, timeout: float | None = None) -> None:
        with self._cv:
            self._arrived += 1
            if self._arrived >= self._parties:
                self._cv.notify_all()
            else:
                self._cv.wait(self._timeout)


def _objects_folder(client: Any) -> str:
    for key, entry in client.folders["root1"]["children"].items():
        if entry["name"] == repo.OBJECTS_DIR_NAME:
            return str(key)
    raise AssertionError("objects folder missing")


def _snapshots_folder(client: Any) -> str:
    for key, entry in client.folders["root1"]["children"].items():
        if entry["name"] == repo.SNAPSHOTS_DIR_NAME:
            return str(key)
    raise AssertionError("snapshot folder missing")


def test_repo_remote_helpers_and_pagination(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    end = time.monotonic() + 30
    assert repo._read_remote_bytes(client, {"_inline_bytes": b"inline"}, end) == b"inline"

    src = tmp_path / "obj.bin"
    src.write_bytes(b"payload")
    client.upload(src, folder_id="root1")
    meta = next(iter(client.folders["root1"]["children"].values()))
    client.http_status_override[str(meta["link"])] = 500
    with pytest.raises(GofileError, match="Repo object HTTP"):
        repo._read_remote_bytes(client, meta, end)
    del client.http_status_override[str(meta["link"])]

    # An empty chunk in the object stream is skipped.
    body = client.http_blobs[str(meta["link"])]
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, body, {}, chunks=[b"", body]) if url == str(meta["link"]) else None
    )
    assert repo._read_remote_bytes(client, meta, end) == body
    client.get_hook = None

    with pytest.raises(GofileError, match="owned Gofile folder"):
        repo._list_folder_all(client, "missing-folder", end)

    class PagedClient(InMemoryGofileRepoClient):
        def info(
            self, code: str, page: int = 1, page_size: int = 1000, **kw: Any
        ) -> dict[str, Any]:
            if page == 1:
                children = {
                    f"c{i}": {"id": f"c{i}", "name": f"f{i}", "type": "file"} for i in range(1000)
                }
                return {
                    "data": {"type": "folder", "children": children},
                    "metadata": {"hasNextPage": True},
                }
            return {
                "data": {
                    "type": "folder",
                    "children": {"z": {"id": "z", "name": "zz", "type": "file"}},
                },
                "metadata": {"hasNextPage": False},
            }

    paged = PagedClient()
    dirs, files = repo._list_folder_all(paged, "root1", end)
    assert len(files) == 1001

    class OddClient(InMemoryGofileRepoClient):
        def info(
            self, code: str, page: int = 1, page_size: int = 1000, **kw: Any
        ) -> dict[str, Any]:
            return {
                "data": {
                    "type": "folder",
                    "children": {
                        "a": {"id": "a", "name": "same", "type": "file"},
                        "a2": {"id": "a", "name": "same", "type": "file"},
                        "b": {"id": 7, "name": "bad", "type": "file"},
                        "c": {"id": "c", "name": "weird", "type": "socket"},
                    },
                },
                "metadata": {"hasNextPage": False},
            }

    odd = OddClient()
    _dirs, odd_files = repo._list_folder_all(odd, "root1", end)
    assert list(odd_files) == ["same"]


def test_repo_config_version_and_snapshot_lookup(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    repo.repo_init(client, "root1", encrypted=False)
    cfg_item = next(
        entry
        for entry in client.folders["root1"]["children"].values()
        if entry["name"] == repo.REPO_CONFIG_NAME
    )
    doc = json.loads(client.http_blobs[str(cfg_item["link"])].decode("utf-8"))
    doc["repo_version"] = 99
    client.http_blobs[str(cfg_item["link"])] = json.dumps(doc).encode("utf-8")
    with pytest.raises(GofileError, match="gft-repo.json version"):
        repo.repo_snapshots(client, "root1")

    fresh = InMemoryGofileRepoClient()
    repo.repo_init(fresh, "root1", encrypted=False)
    with pytest.raises(GofileError, match="Snapshot not found"):
        repo.repo_restore(fresh, "root1", "latest", tmp_path / "none")


def test_repo_backup_upload_failure_and_restore_failures(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    repo.repo_init(client, "root1", encrypted=False)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.bin").write_bytes(b"A" * 5000)
    (src / "b.bin").write_bytes(b"B" * 5000)

    client.upload_error = RuntimeError("upload failed")
    with pytest.raises(RuntimeError):
        repo.repo_backup(
            client, src, "root1", workers=1, min_chunk=1024, avg_chunk=2048, max_chunk=4096
        )
    client.upload_error = None

    backup = repo.repo_backup(client, src, "root1", min_chunk=1024, avg_chunk=2048, max_chunk=4096)
    snap_id = str(backup["snapshot_id"])

    # Missing chunk -> integrity error.
    obj_folder = _objects_folder(client)
    chunk_key = next(iter(client.folders[obj_folder]["children"]))
    chunk_link = str(client.folders[obj_folder]["children"][chunk_key]["link"])
    del client.folders[obj_folder]["children"][chunk_key]
    with pytest.raises(GofileError, match="Missing repository chunk"):
        repo.repo_restore(client, "root1", snap_id, tmp_path / "r_missing")

    # Corrupt chunk payload -> integrity error.
    client.folders[obj_folder]["children"][chunk_key] = {
        "id": chunk_key,
        "name": Path(chunk_link).name,
        "type": "file",
        "size": 5000,
        "md5": "0" * 32,
        "link": chunk_link,
        "canAccess": True,
    }
    client.http_blobs[chunk_link] = b"C" * 5000
    with pytest.raises(GofileError, match="Corrupt repository chunk"):
        repo.repo_restore(client, "root1", snap_id, tmp_path / "r_corrupt")

    # Non-snapshot files inside the snapshot folder are ignored.
    stray = tmp_path / "stray.txt"
    stray.write_bytes(b"stray")
    client.upload(stray, folder_id=_snapshots_folder(client))
    snaps = repo.repo_snapshots(client, "root1")
    assert snaps["count"] >= 1
    chk = repo.repo_check(client, "root1")
    assert chk["snapshots_checked"] >= 1


def test_repo_restore_tampered_snapshot_and_empty_tree(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    repo.repo_init(client, "root1", encrypted=False)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.bin").write_bytes(b"A" * 5000)
    backup = repo.repo_backup(client, src, "root1", min_chunk=1024, avg_chunk=2048, max_chunk=4096)
    snap_folder = _snapshots_folder(client)
    snap_entry = next(
        entry
        for entry in client.folders[snap_folder]["children"].values()
        if str(entry["name"]).endswith(repo.SNAPSHOT_SUFFIX)
    )
    snap_url = str(snap_entry["link"])
    doc = json.loads(client.http_blobs[snap_url].decode("utf-8"))
    doc["files"][0]["sha256"] = "0" * 64
    doc["directories"] = [""]
    client.http_blobs[snap_url] = json.dumps(doc).encode("utf-8")
    with pytest.raises(GofileError, match="Restored file failed SHA-256"):
        repo.repo_restore(client, "root1", str(backup["snapshot_id"]), tmp_path / "tampered")

    # A snapshot that references no chunks at all (empty tree) skips the fetch phase.
    client2 = InMemoryGofileRepoClient()
    repo.repo_init(client2, "root1", encrypted=False)
    empty_src = tmp_path / "empty_src"
    empty_src.mkdir()
    (empty_src / "zero.bin").write_bytes(b"")
    repo.repo_backup(client2, empty_src, "root1", min_chunk=1024, avg_chunk=2048, max_chunk=4096)
    res = repo.repo_restore(client2, "root1", "latest", tmp_path / "empty_out")
    assert res["restored_files"] == 1
    assert (tmp_path / "empty_out" / "zero.bin").read_bytes() == b""


def test_repo_concurrent_chunk_failures(tmp_path: Path) -> None:
    # Two chunk uploads that fail at the same time exercise the error bookkeeping.
    # Two workers over ten chunks keep queued chunks behind the failing pair, so the
    # "an error is already recorded" early return does not depend on thread timing.
    client = InMemoryGofileRepoClient()
    repo.repo_init(client, "root1", encrypted=False)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.bin").write_bytes(b"A" * 20000)
    (src / "b.bin").write_bytes(b"B" * 20000)
    client.upload_barrier = _Rendezvous(2)
    client.upload_error = RuntimeError("chunk upload failed")
    with pytest.raises(RuntimeError, match="chunk upload failed"):
        repo.repo_backup(
            client, src, "root1", workers=2, min_chunk=1024, avg_chunk=2048, max_chunk=4096
        )
    client.upload_barrier = None
    client.upload_error = None

    # Two chunk downloads that fail at the same time abort the restore.
    client2 = InMemoryGofileRepoClient()
    repo.repo_init(client2, "root1", encrypted=False)
    backup = repo.repo_backup(client2, src, "root1", min_chunk=1024, avg_chunk=2048, max_chunk=4096)
    obj_folder = _objects_folder(client2)
    chunk_links = {str(entry["link"]) for entry in client2.folders[obj_folder]["children"].values()}
    barrier = _Rendezvous(2)

    def _fail(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url in chunk_links:
            barrier.wait(timeout=15)
            raise RuntimeError("chunk fetch failed")
        return None

    client2.get_hook = _fail
    with pytest.raises(RuntimeError, match="chunk fetch failed"):
        repo.repo_restore(client2, "root1", str(backup["snapshot_id"]), tmp_path / "rf", workers=2)


def test_repo_check_missing_referenced_chunk(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    repo.repo_init(client, "root1", encrypted=False)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.bin").write_bytes(b"A" * 5000)
    repo.repo_backup(client, src, "root1", min_chunk=1024, avg_chunk=2048, max_chunk=4096)
    obj_folder = _objects_folder(client)
    chunk_key = next(iter(client.folders[obj_folder]["children"]))
    del client.folders[obj_folder]["children"][chunk_key]
    with pytest.raises(GofileError, match="missing 1 referenced chunks"):
        repo.repo_check(client, "root1")
