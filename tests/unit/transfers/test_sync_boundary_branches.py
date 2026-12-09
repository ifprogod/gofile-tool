"""Sync boundaries: push validation, mirror deletes, pull collisions and failures."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import gofile_tool.transfers.sync as sync_mod
from gofile_tool import GofileError
from gofile_tool.transfers.sync import sync_pull, sync_push


def test_sync_boundary_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:

    # --- sync.py branches ---
    monkeypatch.setattr(sync_mod.tree, "MAX_SYNC_PAGES", 1)
    sync_src = tmp_path / "sync_src"
    (sync_src / "newsub").mkdir(parents=True)
    (sync_src / "same.txt").write_bytes(b"same")
    (sync_src / "changed.txt").write_bytes(b"new-bytes")
    (sync_src / "newsub" / "added.txt").write_bytes(b"added")
    same_md5 = hashlib.md5(b"same", usedforsecurity=False).hexdigest()

    class SyncFakeClient:
        deadline = 30.0

        def __init__(self, fail_upload: bool = False) -> None:
            self.fail_upload = fail_upload
            self.deleted: list[str] = []

        def require_owner(self) -> None:
            return None

        def remaining(self, end: float) -> float:
            return 30.0

        def info(self, folder_id: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
            if folder_id == "notfolder":
                return {"data": {"type": "file"}}
            if folder_id == "suborphan":
                return {
                    "data": {"type": "folder", "children": {}},
                    "metadata": {"hasNextPage": False},
                }
            return {
                "data": {
                    "type": "folder",
                    "children": {
                        "c_cycle": {"id": folder_id, "type": "folder", "name": "cyc"},
                        "c_bad": {"id": None, "type": "file", "name": "bad"},
                        "c_same1": {
                            "id": "s1",
                            "type": "file",
                            "name": "same.txt",
                            "size": 4,
                            "md5": same_md5,
                        },
                        "c_same2": {
                            "id": "s2",
                            "type": "file",
                            "name": "same.txt",
                            "size": 4,
                            "md5": same_md5,
                        },
                        "c_chg": {
                            "id": "ch1",
                            "type": "file",
                            "name": "changed.txt",
                            "size": 1,
                            "md5": "0" * 32,
                        },
                        "c_orph": {
                            "id": "or1",
                            "type": "file",
                            "name": "orphan.txt",
                            "size": 2,
                            "md5": "1" * 32,
                        },
                        "c_odir": {"id": "suborphan", "type": "folder", "name": "olddir"},
                        "c_note": {"id": "nt1", "type": "note", "name": "n"},
                    },
                },
                "metadata": {"hasNextPage": True},
            }

        def request(self, *_: Any, **__: Any) -> dict[str, Any]:
            return {"data": {"id": "newsubid"}}

        def upload(self, path: Path, **_: Any) -> dict[str, Any]:
            if self.fail_upload:
                time.sleep(0.01)
                raise GofileError("NETWORK_ERROR", "upload boom")
            return {"file_id": "up1"}

        def delete(self, ids: list[str]) -> dict[str, Any]:
            self.deleted.extend(ids)
            return {"deleted": ids}

    sfc = SyncFakeClient()
    with pytest.raises(GofileError):
        sync_push(sfc, sync_src, "rootfld", workers=0)
    with pytest.raises(GofileError):
        sync_push(sfc, tmp_path / "missing_dir", "rootfld")
    with pytest.raises(GofileError):
        sync_push(sfc, sync_src, "notfolder")

    dry_m = sync_push(sfc, sync_src, "rootfld", workers=2, dry_run=True, mirror=True)
    assert dry_m["planned_remote_deletes"] >= 4
    live_m = sync_push(sfc, sync_src, "rootfld", workers=2, dry_run=False, mirror=True)
    assert live_m["deleted_remote"] >= 4
    with pytest.raises(GofileError):
        sync_push(SyncFakeClient(fail_upload=True), sync_src, "rootfld", workers=1)

    # sync_pull: invalid workers, dry_run, collision, partial failure:
    pull_dir = tmp_path / "pull_dir"
    pull_dir.mkdir()
    (pull_dir / "same.txt").write_bytes(b"same")
    remote_walk = [
        {"id": "1", "name": "same.txt", "size": 4, "md5": same_md5, "_parts": []},
        {"id": "2", "name": "new.txt", "size": 3, "md5": "abc", "_parts": []},
    ]
    pull_client = SimpleNamespace(
        deadline=30.0,
        walk=lambda code, password=None, _end=None: list(remote_walk),
        _get_one=lambda f, out_root, verify, segments=1, _end=None: {"ok": False},
    )
    with pytest.raises(GofileError):
        sync_pull(pull_client, "code", pull_dir, workers=0)
    dp = sync_pull(pull_client, "code", pull_dir, dry_run=True)
    assert dp["skipped"] == 1 and dp["to_download"] == 1
    with pytest.raises(GofileError) as pf_err:
        sync_pull(pull_client, "code", pull_dir, dry_run=False)
    assert pf_err.value.code == "PARTIAL_FAILURE"

    (pull_dir / "new.txt").write_bytes(b"different-size-or-content")
    with pytest.raises(GofileError) as col_p:
        sync_pull(pull_client, "code", pull_dir, dry_run=False)
    assert col_p.value.code == "COLLISION"
    monkeypatch.undo()
