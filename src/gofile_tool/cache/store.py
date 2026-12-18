"""Content-addressed blob store: `~/.cache/gofile-tool/blobs/<aa>/<sha256>` plus a SQLite index.

Blobs are whole files downloaded with `download --use-cache`, keyed by their SHA-256 so a repeat
download can materialize the destination without touching the network. The index maps each blob
to its size and last-access time (LRU quota) and remembers which remote `source_id` produced it.

The store holds **plaintext** data on disk with mode 0600; treat the cache directory as sensitive.
"""

import hashlib
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError

# Default LRU quota: five gibibytes of cached blobs before the oldest are evicted.
DEFAULT_MAX_BLOB_CACHE_BYTES = 5 * (1 << 30)
# `GFT_CACHE_MAX_BYTES` overrides the quota (parsed like other byte-size settings at the CLI).
BLOB_CACHE_ENV_MAX = "GFT_CACHE_MAX_BYTES"
_COPY_CHUNK = 1 << 20


def cache_root() -> Path:
    """Return the blob cache root honoring `XDG_CACHE_HOME` (default `~/.cache`)."""
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return Path(base) / "gofile-tool" / "blobs"


def _parse_max_bytes(raw: Optional[str]) -> Optional[int]:
    if raw is None or not raw.strip():
        return None
    try:
        value = int(raw)
    except ValueError:
        raise GofileError(
            "INVALID_INPUT", f"{BLOB_CACHE_ENV_MAX} must be an integer byte count"
        ) from None
    if value <= 0:
        raise GofileError("INVALID_INPUT", f"{BLOB_CACHE_ENV_MAX} must be positive")
    return value


def _sha256_file(path: Union[str, os.PathLike[str]]) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(_COPY_CHUNK), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


class BlobStore:
    """Thread-safe content-addressed blob cache with LRU quota eviction."""

    def __init__(
        self,
        root: Optional[Union[str, os.PathLike[str]]] = None,
        max_bytes: Optional[int] = None,
    ) -> None:
        base = Path(root) if root is not None else cache_root()
        # The leaf must not be a symlink: a link would redirect every blob write elsewhere.
        if base.is_symlink():
            raise GofileError("UNSAFE_PATH", "Blob cache root must not be a symlink")
        self.root = base
        self.max_bytes = (
            max_bytes
            if max_bytes is not None
            else _parse_max_bytes(os.environ.get(BLOB_CACHE_ENV_MAX))
            or DEFAULT_MAX_BLOB_CACHE_BYTES
        )
        if self.max_bytes <= 0:
            raise GofileError("INVALID_INPUT", "cache size must be positive")
        self._lock = threading.RLock()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.root, 0o700)
        conn: Optional[sqlite3.Connection] = None
        try:
            conn = sqlite3.connect(
                str(self.root / "index.sqlite"), timeout=30.0, check_same_thread=False
            )
            self._conn = conn
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS blobs (
                    sha256 TEXT PRIMARY KEY,
                    size INTEGER NOT NULL,
                    last_access INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sources (
                    source_id TEXT PRIMARY KEY,
                    sha256 TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS blobs_access ON blobs(last_access)")
            conn.execute("CREATE INDEX IF NOT EXISTS sources_sha ON sources(sha256)")
            conn.commit()
        except sqlite3.Error as exc:
            if conn is not None:
                conn.close()
            raise GofileError("FILESYSTEM_ERROR", f"Cannot open blob cache index: {exc}") from None

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "BlobStore":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    # --- paths ------------------------------------------------------------
    def blob_path(self, sha256: str) -> Path:
        if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
            raise GofileError("INVALID_INPUT", "blob digest must be a lowercase SHA-256 hex string")
        return self.root / sha256[:2] / sha256

    # --- writes -----------------------------------------------------------
    def put_file(self, path: Union[str, os.PathLike[str]], source_id: Optional[str] = None) -> str:
        """Store the file at `path` under its SHA-256; return the digest.

        An already-present blob is kept as-is (only its access time is refreshed). Cache
        maintenance failures never corrupt an existing blob: the copy lands in a temp name
        that is atomically renamed into place.
        """
        sha, size = _sha256_file(path)
        dest = self.blob_path(sha)
        with self._lock:
            dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if not dest.exists():
                temp = dest.with_name(dest.name + f".tmp{os.getpid()}-{uuid.uuid4().hex[:8]}")
                fd = os.open(
                    temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600
                )
                try:
                    with os.fdopen(fd, "wb") as out, open(path, "rb") as src:
                        for chunk in iter(lambda: src.read(_COPY_CHUNK), b""):
                            out.write(chunk)
                        out.flush()
                        os.fsync(out.fileno())
                except BaseException:
                    with _suppress_os_error():
                        os.unlink(temp)
                    raise
                os.replace(temp, dest)
                os.chmod(dest, 0o600)
            now = int(time.time())
            self._conn.execute(
                """
                INSERT INTO blobs(sha256, size, last_access) VALUES (?, ?, ?)
                ON CONFLICT(sha256) DO UPDATE SET last_access = excluded.last_access
                """,
                (sha, size, now),
            )
            if source_id:
                self._conn.execute(
                    """
                    INSERT INTO sources(source_id, sha256) VALUES (?, ?)
                    ON CONFLICT(source_id) DO UPDATE SET sha256 = excluded.sha256
                    """,
                    (source_id, sha),
                )
            self._conn.commit()
            self._evict(protected={sha})
        return sha

    # --- reads ------------------------------------------------------------
    def lookup_source(self, source_id: str) -> Optional[str]:
        """Return the SHA-256 previously bound to `source_id`, or `None`."""
        with self._lock:
            row = self._conn.execute(
                "SELECT sha256 FROM sources WHERE source_id = ?", (source_id,)
            ).fetchone()
        return str(row[0]) if row else None

    def has_blob(self, sha256: str) -> bool:
        path = self.blob_path(sha256)
        with self._lock:
            row = self._conn.execute(
                "SELECT size FROM blobs WHERE sha256 = ?", (sha256,)
            ).fetchone()
        if row is None:
            return False
        try:
            return path.is_file() and path.stat().st_size == int(row[0])
        except OSError:
            return False

    def touch(self, sha256: str) -> None:
        """Refresh the blob's last-access time for LRU accounting (best-effort).

        Hit paths that materialize a blob without ``copy_to`` must call this,
        or a heavily reused blob keeps its insertion time and becomes the first
        candidate for eviction when the quota is exceeded.
        """
        with self._lock:
            self._conn.execute(
                "UPDATE blobs SET last_access = ? WHERE sha256 = ?",
                (int(time.time()), sha256),
            )
            self._conn.commit()

    def copy_to(self, sha256: str, dest: Union[str, os.PathLike[str]]) -> int:
        """Copy the blob for `sha256` to `dest` (caller ensures `dest` does not exist)."""
        src_path = self.blob_path(sha256)
        with self._lock:
            row = self._conn.execute(
                "SELECT size FROM blobs WHERE sha256 = ?", (sha256,)
            ).fetchone()
        if row is None:
            raise GofileError("NOT_FOUND", f"Blob {sha256[:16]}… is not in the cache")
        temp = Path(str(dest) + f".gftcache{os.getpid()}")
        fd = os.open(
            temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600
        )
        written = 0
        try:
            with os.fdopen(fd, "wb") as out, open(src_path, "rb") as src:
                for chunk in iter(lambda: src.read(_COPY_CHUNK), b""):
                    out.write(chunk)
                    written += len(chunk)
                out.flush()
                os.fsync(out.fileno())
        except BaseException:
            with _suppress_os_error():
                os.unlink(temp)
            raise
        if written != int(row[0]):
            with _suppress_os_error():
                os.unlink(temp)
            raise GofileError(
                "INTEGRITY_ERROR", "Cached blob shrank on disk; run `gft cache purge`"
            )
        os.replace(temp, dest)
        with self._lock:
            self._conn.execute(
                "UPDATE blobs SET last_access = ? WHERE sha256 = ?",
                (int(time.time()), sha256),
            )
            self._conn.commit()
        return written

    # --- maintenance ------------------------------------------------------
    def stats(self) -> dict[str, Any]:
        """Return cache usage: blob count, bytes, quota, and bound source count."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(size), 0) FROM blobs"
            ).fetchone()
            sources = self._conn.execute("SELECT COUNT(*) FROM sources").fetchone()
        return {
            "root": str(self.root),
            "blobs": int(row[0]),
            "bytes": int(row[1]),
            "max_bytes": self.max_bytes,
            "sources": int(sources[0]),
        }

    def purge(self) -> dict[str, Any]:
        """Remove every blob and index row; return `{removed, bytes}`."""
        removed = 0
        freed = 0
        with self._lock:
            rows = self._conn.execute("SELECT sha256, size FROM blobs").fetchall()
            for sha, size in rows:
                path = self.root / sha[:2] / sha
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    pass
                removed += 1
                freed += int(size)
            self._conn.execute("DELETE FROM blobs")
            self._conn.execute("DELETE FROM sources")
            self._conn.commit()
        return {"removed": removed, "bytes": freed}

    def _evict(self, protected: set[str]) -> None:
        """Delete least-recently-used blobs until the store fits the quota (lock held)."""
        total = int(self._conn.execute("SELECT COALESCE(SUM(size), 0) FROM blobs").fetchone()[0])
        if total <= self.max_bytes:
            return
        rows = self._conn.execute(
            "SELECT sha256, size FROM blobs ORDER BY last_access ASC"
        ).fetchall()
        for sha, size in rows:
            if total <= self.max_bytes:
                break
            if sha in protected:
                continue
            try:
                os.unlink(self.root / sha[:2] / sha)
            except FileNotFoundError:
                pass
            except OSError:
                # A locked or busy blob stays indexed; eviction continues with the next one.
                continue
            self._conn.execute("DELETE FROM blobs WHERE sha256 = ?", (sha,))
            self._conn.execute("DELETE FROM sources WHERE sha256 = ?", (sha,))
            total -= int(size)
        self._conn.commit()


class _suppress_os_error:
    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        return isinstance(exc, OSError)
