"""Sync hash cache: symlinked database, vanished files, driver failures."""

from __future__ import annotations

import contextlib
import sqlite3
import time
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers.hash_cache import LocalHashCache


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
