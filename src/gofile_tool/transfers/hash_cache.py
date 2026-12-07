"""Persistent SQLite WAL local inode/mtime hash cache for zero-disk-read incremental sync.

Maps `(rel_path, st_dev, st_ino, st_size, st_mtime_ns)` to `(md5, sha256)` so repeated
`sync` and `repo backup` runs skip re-reading multi-terabyte unchanged local trees.
"""

import contextlib
import os
import sqlite3
import threading
from pathlib import Path
from typing import Callable, Iterator, Mapping, Optional, Sequence, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.source import hashes, open_source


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
        try:
            with contextlib.closing(sqlite3.connect(str(self.path), timeout=30.0)) as conn:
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
            raise GofileError("FILESYSTEM_ERROR", f"Cannot initialize hash cache: {exc}") from None

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open one serialized connection; driver failures become `GofileError`."""
        with self._lock:
            try:
                with contextlib.closing(sqlite3.connect(str(self.path), timeout=30.0)) as conn:
                    yield conn
            except sqlite3.Error as exc:
                raise GofileError("FILESYSTEM_ERROR", f"Hash cache failure: {exc}") from None

    def lookup(self, rel_path: str, st: os.stat_result) -> Optional[dict[str, str]]:
        """Return cached `{'md5': ..., 'sha256': ...}` when stat signature matches, else `None`."""
        with self._connect() as conn:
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
        with self._connect() as conn:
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
        with self._connect() as conn:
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
        with self._connect() as conn:
            existing = [r[0] for r in conn.execute("SELECT rel_path FROM file_hashes").fetchall()]
            stale = [(p,) for p in existing if not os.path.lexists(base / p)]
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
    ) -> tuple[dict[str, dict[str, str]], dict[str, int]]:
        """Resolve digests for `files`, hashing only cache misses unless `force_checksum=True`.

        A file that vanished after planning is skipped and counted in `vanished` instead of
        failing the whole run. Unless `prune=False`, rows for paths that no longer exist are
        deleted afterwards so the cache cannot grow without bound.
        """
        resolved: dict[str, dict[str, str]] = {}
        updates: list[tuple[str, os.stat_result, Mapping[str, str]]] = []
        hits = 0
        misses = 0
        vanished = 0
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
                # `open_source` reports every failed open as UNSAFE_PATH; only a path that is
                # really gone is skipped, while symlinks and unreadable files still fail.
                if exc.code != "UNSAFE_PATH" or os.path.lexists(full):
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
