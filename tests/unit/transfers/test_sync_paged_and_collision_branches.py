"""Sync branches: paged client failures, pull collisions by size and MD5."""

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


def test_sync_paged_client_failures_and_pull_collisions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 10. sync.py: page += 1 (70), 2 concurrent failing workers (203->exit),
    # sync_pull same-size different-md5 COLLISION (267->270), and sync_pull to_fetch==[] (288->296):
    monkeypatch.setattr(sync_mod.tree, "MAX_SYNC_PAGES", 2)
    s_dir = tmp_path / "s_dir"
    s_dir.mkdir()
    (s_dir / "f1.txt").write_bytes(b"111")
    (s_dir / "f2.txt").write_bytes(b"222")
    (s_dir / "f3.txt").write_bytes(b"333")

    class SyncPagedFailClient:
        deadline = 30.0

        def require_owner(self) -> None:
            return None

        def remaining(self, end: float) -> float:
            return 30.0

        def info(self, folder_id: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
            if page == 1:
                kids = {
                    f"c{i}": {
                        "id": f"id{i}",
                        "type": "file",
                        "name": f"r{i}.bin",
                        "size": 1,
                        "md5": "00",
                    }
                    for i in range(1000)
                }
                return {
                    "data": {"type": "folder", "children": kids},
                    "metadata": {"hasNextPage": True},
                }
            return {"data": {"type": "folder", "children": {}}, "metadata": {"hasNextPage": False}}

        def upload(self, path: Path, **_: Any) -> dict[str, Any]:
            time.sleep(0.02)
            raise GofileError("NETWORK_ERROR", "both fail")

    with pytest.raises(GofileError):
        sync_push(SyncPagedFailClient(), s_dir, "rootfld", workers=2)

    p_dir2 = tmp_path / "p_dir2"
    p_dir2.mkdir()
    (p_dir2 / "eq.txt").write_bytes(b"abcd")
    eq_md5 = hashlib.md5(b"abcd", usedforsecurity=False).hexdigest()
    # All files already match -> to_fetch == [] (288->296):
    noop_pull = sync_pull(
        SimpleNamespace(
            deadline=30.0,
            walk=lambda *a, **k: [
                {"id": "1", "name": "eq.txt", "size": 4, "md5": eq_md5, "_parts": []}
            ],
        ),
        "c",
        p_dir2,
        dry_run=False,
    )
    assert noop_pull["downloaded"] == 0 and noop_pull["skipped"] == 1
    # Same size (4 bytes) but different MD5 -> COLLISION (267->270):
    with pytest.raises(GofileError) as col_md5:
        sync_pull(
            SimpleNamespace(
                deadline=30.0,
                walk=lambda *a, **k: [
                    {"id": "1", "name": "eq.txt", "size": 4, "md5": "0" * 32, "_parts": []}
                ],
            ),
            "c",
            p_dir2,
            dry_run=False,
        )
    assert col_md5.value.code == "COLLISION"
    monkeypatch.undo()
