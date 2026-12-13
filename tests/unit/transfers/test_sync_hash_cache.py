"""Sync hash cache: symlinked database, vanished files, driver failures."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import threading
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
    cache.close()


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
    cache.close()


def _tree(root: Path, count: int) -> list[dict[str, str]]:
    root.mkdir(parents=True, exist_ok=True)
    files = []
    for index in range(count):
        name = f"f{index:04d}.txt"
        (root / name).write_bytes(f"payload-{index}".encode())
        files.append({"path": name})
    return files


def test_hash_tree_resolves_files_on_a_pool(tmp_path: Path) -> None:
    src = tmp_path / "tree"
    files = _tree(src, 12)
    (src / "gone.txt").unlink(missing_ok=True)
    files.insert(5, {"path": "gone.txt"})
    cache = LocalHashCache(tmp_path / "hashes.sqlite3")
    end = time.monotonic() + 30

    serial, serial_stats = cache.hash_tree(src, files, end, lambda e: 30.0)
    assert serial_stats == {"cache_hits": 0, "cache_misses": 12, "vanished": 1, "pruned": 0}

    parallel, parallel_stats = cache.hash_tree(src, files, end, lambda e: 30.0, workers=4)
    assert parallel == serial
    assert parallel_stats == {"cache_hits": 12, "cache_misses": 0, "vanished": 1, "pruned": 0}

    (src / "f0000.txt").write_bytes(b"changed")
    mixed, mixed_stats = cache.hash_tree(src, files, end, lambda e: 30.0, workers=4)
    assert mixed["f0000.txt"] != serial["f0000.txt"]
    assert mixed_stats == {"cache_hits": 11, "cache_misses": 1, "vanished": 1, "pruned": 0}
    cache.close()


def test_hash_tree_fails_on_a_symlink_before_it_hashes_anything(
    tmp_path: Path, monkeypatch
) -> None:
    from gofile_tool.transfers import hash_cache as module

    src = tmp_path / "tree"
    files = _tree(src, 200)
    (src / "link.txt").symlink_to(src / "f0000.txt")
    files.insert(2, {"path": "link.txt"})
    cache = LocalHashCache(tmp_path / "hashes.sqlite3")
    real_hashes = module.hashes
    hashed: list[int] = []
    lock = threading.Lock()

    def counting_hashes(fh, end: float, remaining_fn) -> dict[str, str]:
        with lock:
            hashed.append(os.fstat(fh.fileno()).st_ino)
        return real_hashes(fh, end, remaining_fn)

    monkeypatch.setattr(module, "hashes", counting_hashes)
    with pytest.raises(GofileError) as caught:
        cache.hash_tree(src, files, time.monotonic() + 30, lambda e: 30.0, workers=4)
    assert caught.value.code == "UNSAFE_PATH"
    # Every file is looked up before any file is hashed, so the third file stops the run early.
    assert hashed == []
    cache.close()


def test_hash_tree_stops_hashing_after_a_pool_failure(tmp_path: Path, monkeypatch) -> None:
    from gofile_tool.transfers import hash_cache as module

    src = tmp_path / "tree"
    files = _tree(src, 200)
    victim = (src / files[1]["path"]).stat().st_ino
    cache = LocalHashCache(tmp_path / "hashes.sqlite3")
    real_hashes = module.hashes
    hashed: list[int] = []
    lock = threading.Lock()

    def failing_hashes(fh, end: float, remaining_fn) -> dict[str, str]:
        inode = os.fstat(fh.fileno()).st_ino
        with lock:
            hashed.append(inode)
        if inode == victim:
            raise GofileError("INTEGRITY_ERROR", "Hashing failed")
        time.sleep(0.005)
        return real_hashes(fh, end, remaining_fn)

    monkeypatch.setattr(module, "hashes", failing_hashes)
    with pytest.raises(GofileError) as caught:
        cache.hash_tree(src, files, time.monotonic() + 30, lambda e: 30.0, workers=4)
    assert caught.value.code == "INTEGRITY_ERROR"
    # The second file failed, so the files that were not started yet are not hashed.
    assert len(hashed) < 30
    cache.close()


def test_hash_tree_fails_when_a_miss_changes_before_it_is_hashed(
    tmp_path: Path, monkeypatch
) -> None:
    from gofile_tool.transfers import hash_cache as module

    src = tmp_path / "tree"
    files = _tree(src, 6)
    cache = LocalHashCache(tmp_path / "hashes.sqlite3")
    real_hashes = module.hashes
    lock = threading.Lock()
    calls: list[int] = []

    def swapping_hashes(fh, end: float, remaining_fn) -> dict[str, str]:
        with lock:
            first = not calls
            calls.append(1)
        if first:
            # Replace a later miss while the pool is hashing the first one.
            (src / "replacement.tmp").write_bytes(b"replacement")
            os.replace(src / "replacement.tmp", src / files[5]["path"])
        return real_hashes(fh, end, remaining_fn)

    monkeypatch.setattr(module, "hashes", swapping_hashes)
    with pytest.raises(GofileError, match="File changed after it was looked up: f0005.txt"):
        cache.hash_tree(src, files, time.monotonic() + 30, lambda e: 30.0, workers=4)
    with contextlib.closing(sqlite3.connect(str(tmp_path / "hashes.sqlite3"))) as conn:
        assert conn.execute("SELECT COUNT(*) FROM file_hashes").fetchone() == (0,)
    cache.close()


def test_hash_tree_skips_a_miss_that_vanishes_before_it_is_hashed(
    tmp_path: Path, monkeypatch
) -> None:
    from gofile_tool.transfers import hash_cache as module

    src = tmp_path / "tree"
    files = _tree(src, 6)
    cache = LocalHashCache(tmp_path / "hashes.sqlite3")
    real_hashes = module.hashes
    lock = threading.Lock()
    calls: list[int] = []

    def removing_hashes(fh, end: float, remaining_fn) -> dict[str, str]:
        with lock:
            first = not calls
            calls.append(1)
        if first:
            (src / files[5]["path"]).unlink()
        return real_hashes(fh, end, remaining_fn)

    monkeypatch.setattr(module, "hashes", removing_hashes)
    resolved, stats = cache.hash_tree(src, files, time.monotonic() + 30, lambda e: 30.0, workers=4)
    assert sorted(resolved) == [item["path"] for item in files[:5]]
    assert stats == {"cache_hits": 0, "cache_misses": 5, "vanished": 1, "pruned": 0}
    cache.close()


def test_hash_cache_closes_its_connection_when_setup_fails(tmp_path: Path, monkeypatch) -> None:
    from gofile_tool.transfers import hash_cache as module

    def failing_chmod(path, mode, **kwargs) -> None:
        raise OSError("chmod denied")

    monkeypatch.setattr(module.os, "chmod", failing_chmod)
    with pytest.raises(GofileError, match="Cannot initialize hash cache"):
        LocalHashCache(tmp_path / "hashes.sqlite3")


def test_hash_cache_close_releases_the_database(tmp_path: Path) -> None:
    db_path = tmp_path / "hashes.sqlite3"
    cache = LocalHashCache(db_path)
    cache.store_many([("a.txt", tmp_path.stat(), {"md5": "0", "sha256": "0"})])
    cache.close()
    with pytest.raises(GofileError) as caught:
        cache.lookup("a.txt", tmp_path.stat())
    assert caught.value.code == "FILESYSTEM_ERROR"
    # The row is still there for the next process that opens the cache.
    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        assert conn.execute("SELECT COUNT(*) FROM file_hashes").fetchone() == (1,)
