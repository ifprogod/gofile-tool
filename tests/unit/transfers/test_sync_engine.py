"""Sync engine: SQLite hash cache, concurrent dedup, dry-run reporting, keep strategies."""

from __future__ import annotations

from pathlib import Path

import pytest

from gofile_tool.api import dedup
from gofile_tool.errors import GofileError
from gofile_tool.transfers import sync
from tests.support.repo_client import InMemoryGofileRepoClient


def test_sync_with_sqlite_hash_cache_and_concurrent_dedup(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "sync_src"
    src.mkdir()
    (src / "a.txt").write_bytes(b"hello sync cache")
    db_path = tmp_path / "hashes.sqlite3"

    r1 = sync.sync_push(client, src, "root1", hash_cache=db_path)
    assert r1["uploaded"] == 1
    # The second sync_push hits the SQLite hash_cache (0 disk re-hash misses).
    r2 = sync.sync_push(client, src, "root1", hash_cache=db_path)
    assert r2["skipped"] == 1

    r3 = sync.sync_bidirectional(client, src, "root1", hash_cache=db_path)
    assert r3["uploaded"] == 0 and r3["downloaded"] == 0
    assert r3["pull"]["skipped"] == 1 and r3["push"]["skipped"] == 1

    # Concurrent BFS dedup across nested subfolders
    sub = client.manage("mkdir", "root1", value="nested")["data"]["id"]
    dup = tmp_path / "dup.txt"
    dup.write_bytes(b"hello sync cache")
    client.upload(dup, folder_id=sub)
    dd = dedup.dedup_folder(client, "root1", recursive=True, apply=True)
    assert dd["duplicate_files"] == 1 and dd["deleted_files"] == 1


def test_sync_push_dry_run_reports_hash_cache(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "s"
    src.mkdir()
    (src / "a.txt").write_bytes(b"hello sync cache")
    db_path = tmp_path / "hashes.sqlite3"
    res = sync.sync_push(client, src, "root1", dry_run=True, hash_cache=db_path)
    assert res["dry_run"] is True and res["to_upload"] == 1
    assert res["hash_cache"]["cache_hits"] == 0 and res["hash_cache"]["cache_misses"] == 1


def test_dedup_keep_strategy_validation(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    with pytest.raises(GofileError, match="keep"):
        dedup.dedup_folder(client, "root1", keep="bogus")

    a = tmp_path / "a.txt"
    a.write_bytes(b"same-content")
    b = tmp_path / "b.txt"
    b.write_bytes(b"same-content")
    client.upload(a, folder_id="root1")
    client.upload(b, folder_id="root1")
    res = dedup.dedup_folder(client, "root1", keep="newest")
    assert res["duplicate_files"] == 1
    assert res["keep"] == "newest"
