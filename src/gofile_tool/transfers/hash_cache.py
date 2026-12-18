"""Persistent SQLite WAL local inode/mtime hash cache for incremental sync.

Maps `(rel_path, st_dev, st_ino, st_size, st_mtime_ns)` to `(md5, sha256)`, so repeated `sync` and
`repo backup` runs skip re-reading unchanged local trees.
"""

import contextlib
import os
import sqlite3
import threading
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.source import hashes, identity, open_source
from gofile_tool.transfers.pool import windowed_map

# Rows are read back in batches of this size, so pruning a large cache holds one batch and the
# stale rows instead of every cached path.
_PRUNE_BATCH_ROWS = 10_000

# One hashed cache miss: its path, the stat signature to store it under, and its digests.
_CacheRow = tuple[str, os.stat_result, dict[str, str]]

# One cache miss waiting to be hashed: its path, its stat signature, and the identity the lookup
# saw, which the reopened file must still match.
_Miss = tuple[str, os.stat_result, dict[str, int]]


class LocalHashCache:
    """Thread-safe SQLite WAL digest cache keyed by filesystem stat metadata."""

    def __init__(self, db_path: Union[str, os.PathLike[str]]) -> None:
        raw = Path(db_path)
        # A symlink would let the cache write its database through to another file, so the
        # leaf is checked before it is resolved (parent directories may be symlinked).
        if raw.is_symlink():
            raise GofileError("UNSAFE_PATH", "Symlink hash cache rejected")
        self.path = raw.resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        conn: Optional[sqlite3.Connection] = None
        try:
            # One connection serves the whole cache: opening one per lookup made every cached
            # file pay for a connect, a WAL open, and a close.
            conn = sqlite3.connect(str(self.path), timeout=30.0, check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS file_hashes (
                    rel_path TEXT PRIMARY KEY,
                    dev INTEGER NOT NULL,
                    ino INTEGER NOT NULL,
                    size INTEGER NOT NULL,
                    mtime_ns INTEGER NOT NULL,
                    md5 TEXT NOT NULL,
                    sha256 TEXT NOT NULL
                )
                """
            )
            conn.commit()
            os.chmod(self.path, 0o600)
        except (sqlite3.Error, OSError) as exc:
            if conn is not None:
                conn.close()
            raise GofileError("FILESYSTEM_ERROR", f"Cannot initialize hash cache: {exc}") from None
        self._conn = conn

    @contextlib.contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        """Use the cache's connection under its lock; driver failures become `GofileError`."""
        with self._lock:
            try:
                yield self._conn
            except sqlite3.Error as exc:
                raise GofileError("FILESYSTEM_ERROR", f"Hash cache failure: {exc}") from None

    def close(self) -> None:
        """Close the cache connection; the cache must not be used afterwards."""
        with self._lock:
            self._conn.close()

    def lookup(self, rel_path: str, st: os.stat_result) -> Optional[dict[str, str]]:
        """Return cached `{'md5': ..., 'sha256': ...}` when stat signature matches, else `None`."""
        with self._db() as conn:
            row = conn.execute(
                "SELECT dev, ino, size, mtime_ns, md5, sha256 FROM file_hashes WHERE rel_path = ?",
                (rel_path,),
            ).fetchone()
        if row is None:
            return None
        dev, ino, size, mtime_ns, md5_hex, sha256_hex = row
        if (dev, ino, size, mtime_ns) != (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns):
            return None
        return {"md5": str(md5_hex), "sha256": str(sha256_hex)}

    def store_many(self, entries: Sequence[tuple[str, os.stat_result, Mapping[str, str]]]) -> None:
        """Persist a batch of `(rel_path, stat_result, {'md5', 'sha256'})` rows atomically."""
        if not entries:
            return
        rows = [
            (
                rel,
                st.st_dev,
                st.st_ino,
                st.st_size,
                st.st_mtime_ns,
                dig["md5"],
                dig["sha256"],
            )
            for rel, st, dig in entries
        ]
        with self._db() as conn:
            conn.executemany(
                """
                INSERT INTO file_hashes (rel_path, dev, ino, size, mtime_ns, md5, sha256)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    dev=excluded.dev,
                    ino=excluded.ino,
                    size=excluded.size,
                    mtime_ns=excluded.mtime_ns,
                    md5=excluded.md5,
                    sha256=excluded.sha256
                """,
                rows,
            )
            conn.commit()

    def prune_missing(self, active_rel_paths: Sequence[str]) -> int:
        """Delete stale cache rows no longer present in `active_rel_paths`."""
        keep = set(active_rel_paths)
        with self._db() as conn:
            existing = [r[0] for r in conn.execute("SELECT rel_path FROM file_hashes").fetchall()]
            stale = [(p,) for p in existing if p not in keep]
            if stale:
                conn.executemany("DELETE FROM file_hashes WHERE rel_path = ?", stale)
                conn.commit()
        return len(stale)

    def prune_vanished(self, root: Union[str, os.PathLike[str]]) -> int:
        """Delete rows whose `root`-relative path no longer exists on disk.

        Existence is checked instead of comparing against one plan, so rows for files that
        the current selection merely excludes are kept.
        """
        base = Path(root)
        stale: list[tuple[str]] = []
        with self._db() as conn:
            cursor = conn.execute("SELECT rel_path FROM file_hashes")
            while True:
                rows = cursor.fetchmany(_PRUNE_BATCH_ROWS)
                if not rows:
                    break
                stale.extend((p,) for (p,) in rows if not os.path.lexists(base / p))
            if stale:
                conn.executemany("DELETE FROM file_hashes WHERE rel_path = ?", stale)
                conn.commit()
        return len(stale)

    def hash_tree(
        self,
        root: Path,
        files: Sequence[Mapping[str, object]],
        end: float,
        remaining_fn: Callable[[float], float],
        *,
        force_checksum: bool = False,
        prune: bool = True,
        workers: int = 1,
    ) -> tuple[dict[str, dict[str, str]], dict[str, int]]:
        """Resolve digests for `files`, hashing only cache misses unless `force_checksum=True`.

        A file that vanished after planning is skipped and counted in `vanished` instead of
        failing the whole run. Unless `prune=False`, rows for paths that no longer exist are
        deleted afterwards so the cache cannot grow without bound. With `workers` above one the
        cache lookups stay in order on the calling thread, because a lookup is cheaper than
        dispatching it, and only the misses are hashed on a pool.
        """
        resolved: dict[str, dict[str, str]] = {}
        updates: list[tuple[str, os.stat_result, Mapping[str, str]]] = []
        hits = 0
        misses = 0
        vanished = 0

        def _vanished(exc: GofileError, full: Path) -> bool:
            """Report whether a failed open means the path no longer exists.

            `open_source` reports every failed open as UNSAFE_PATH; only a path that no longer
            exists is skipped, while symlinks and unreadable files still fail.
            """
            return exc.code == "UNSAFE_PATH" and not os.path.lexists(full)

        def _hash_miss(miss: _Miss) -> Optional[_CacheRow]:
            """Reopen one cache miss, revalidate it, and hash it; `None` when it vanished.

            The lookup closed the file, so the reopened descriptor must still be the file that
            was looked up; otherwise the digest would be stored under the wrong signature.
            """
            rel, st, expected = miss
            full = root / rel
            try:
                with open_source(full) as fh:
                    if identity(fh) != expected:
                        raise GofileError(
                            "INTEGRITY_ERROR", f"File changed after it was looked up: {rel}"
                        )
                    dig = hashes(fh, end, remaining_fn)
                return rel, st, dig
            except GofileError as exc:
                if not _vanished(exc, full):
                    raise
                return None

        if workers > 1 and len(files) > 1:
            pending: list[_Miss] = []
            for item in files:
                rel = str(item["path"])
                full = root / rel
                try:
                    with open_source(full) as fh:
                        st = os.fstat(fh.fileno())
                        cached = None if force_checksum else self.lookup(rel, st)
                        if cached is not None:
                            resolved[rel] = cached
                            hits += 1
                        else:
                            pending.append((rel, st, identity(fh)))
                except GofileError as exc:
                    if not _vanished(exc, full):
                        raise
                    vanished += 1
            if pending:
                pool_workers = min(workers, os.cpu_count() or 4, 32, len(pending))
                pool = ThreadPoolExecutor(max_workers=pool_workers)
                try:
                    for row in windowed_map(pool, _hash_miss, pending, pool_workers):
                        if row is None:
                            vanished += 1
                            continue
                        rel, st, dig = row
                        resolved[rel] = dig
                        updates.append((rel, st, dig))
                        misses += 1
                except BaseException:
                    # Misses that were not started yet must not be hashed after the run failed.
                    pool.shutdown(wait=True, cancel_futures=True)
                    raise
                pool.shutdown(wait=True)
        else:
            for item in files:
                rel = str(item["path"])
                full = root / rel
                try:
                    with open_source(full) as fh:
                        st = os.fstat(fh.fileno())
                        cached = None if force_checksum else self.lookup(rel, st)
                        if cached is not None:
                            resolved[rel] = cached
                            hits += 1
                        else:
                            dig = hashes(fh, end, remaining_fn)
                            resolved[rel] = dig
                            updates.append((rel, st, dig))
                            misses += 1
                except GofileError as exc:
                    if not _vanished(exc, full):
                        raise
                    vanished += 1
        self.store_many(updates)
        pruned = self.prune_vanished(root) if prune else 0
        return resolved, {
            "cache_hits": hits,
            "cache_misses": misses,
            "vanished": vanished,
            "pruned": pruned,
        }
