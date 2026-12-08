"""Reconcile upload job with a paged client and an in-memory journal."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import gofile_tool.jobs.reconcile as reconcile_mod
from gofile_tool.jobs.reconcile import reconcile_upload_job


def test_reconcile_upload_job_with_paged_and_in_memory_journals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 5. reconcile.py: page += 1 (1000 children + MAX_RECONCILE_PAGES=2), confirmed_done dry-run (132->89),
    # and apply=True when neither json_file nor sqlite_file exists on disk (194->198):
    monkeypatch.setattr(reconcile_mod, "MAX_RECONCILE_PAGES", 2)

    class PagedRecClient:
        deadline = 30.0

        def require_owner(self) -> None:
            return None

        def info(self, code: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
            if page == 1:
                kids = [
                    {"id": f"k{i}", "type": "file", "name": f"o{i}.bin", "size": 1, "md5": "00"}
                    for i in range(999)
                ] + [{"id": "match1", "type": "file", "name": "a.bin", "size": 1, "md5": "aa"}]
                return {
                    "data": {"type": "folder", "children": kids},
                    "metadata": {"hasNextPage": True},
                }
            return {"data": {"type": "folder", "children": []}, "metadata": {"hasNextPage": False}}

    mem_state: dict[str, Any] = {
        "version": 1,
        "binding": "b",
        "directories": {"": "rootid"},
        "files": {"a.bin": {"size": 1, "md5": "aa", "sha256": "bb", "state": "pending"}},
        "inflight": [{"kind": "upload", "path": "a.bin"}],
    }

    class MemJournal:
        def __enter__(self) -> MemJournal:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> dict[str, Any]:
            return mem_state

        def write(self, st: dict[str, Any]) -> None:
            mem_state.update(st)

    empty_dir_j = tmp_path / "mem_j"
    empty_dir_j.mkdir()
    monkeypatch.setattr(reconcile_mod, "open_journal", lambda root: MemJournal())
    dry_rec = reconcile_upload_job(PagedRecClient(), empty_dir_j, apply=False)
    assert dry_rec["actions"][0]["resolution"] == "confirmed_done"
    app_rec = reconcile_upload_job(PagedRecClient(), empty_dir_j, apply=True)
    assert "backup" not in app_rec
    monkeypatch.undo()
