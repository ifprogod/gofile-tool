"""SQLite-WAL job journal with per-event rows and snapshot reads."""

import contextlib
import json
import os
import sqlite3
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path
from typing import Any, Optional, Union
from urllib.parse import quote

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import SafeStore

# Bound parameters per `IN (...)` lookup; far below SQLite's own variable limit.
_ROW_LOOKUP_CHUNK = 500


def sqlite_readonly_uri(db_path: Path) -> str:
    """Build a read-only SQLite URI that survives `?`, `#`, `%`, and spaces in the path."""
    return f"file:{quote(db_path.as_posix(), safe='/:')}?mode=ro"


class SQLiteJournal:
    """High-scale O(1) per-row WAL journal supporting 1,000,000+ files without full rewrites."""

    def __init__(self, directory: Union[str, os.PathLike[str]]) -> None:
        self.directory = Path(directory)
        self.store = SafeStore(directory, {"name": "state"})
        self.db_path = self.directory / "state.sqlite3"
        self.conn: Optional[sqlite3.Connection] = None

    def __enter__(self) -> "SQLiteJournal":
        self.store.__enter__()
        conn: Optional[sqlite3.Connection] = None
        try:
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS directories (
                    path TEXT PRIMARY KEY, folder_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS files (
                    path TEXT PRIMARY KEY,
                    sha256 TEXT NOT NULL,
                    md5 TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    state TEXT NOT NULL,
                    file_id TEXT
                );
                """
            )
            conn.commit()
        except sqlite3.Error as exc:
            # A truncated, foreign or unreadable journal is an operator-visible
            # condition, never a raw driver traceback; release the store lock too.
            if conn is not None:
                conn.close()
            self.store.__exit__(None, None, None)
            raise GofileError(
                "FILESYSTEM_ERROR", f"Cannot open SQLite job journal: {exc}"
            ) from None
        self.conn = conn
        return self

    def __exit__(self, *args: object) -> None:
        try:
            if self.conn is not None:
                self.conn.close()
                self.conn = None
        finally:
            self.store.__exit__(*args)

    def _db(self) -> sqlite3.Connection:
        if self.conn is None:
            raise GofileError("INTERNAL_ERROR", "SQLiteJournal connection is not open")
        return self.conn

    @contextlib.contextmanager
    def _driver_errors(self, action: str) -> Iterator[None]:
        """Report SQLite driver failures as operator-visible `GofileError`, not tracebacks."""
        try:
            yield
        except sqlite3.Error as exc:
            raise GofileError(
                "FILESYSTEM_ERROR", f"SQLite job journal {action} failed: {exc}"
            ) from None

    @staticmethod
    def _encode_inflight(conn: sqlite3.Connection, inflight: object) -> None:
        try:
            encoded = json.dumps(inflight)
        except (TypeError, ValueError, RecursionError):
            raise GofileError("INVALID_INPUT", "Job journal inflight marker is malformed") from None
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('inflight', ?)", (encoded,))

    def has_state(self) -> bool:
        """Report whether a snapshot was ever written, without reading any ledger row."""
        conn = self._db()
        with self._driver_errors("read"):
            return conn.execute("SELECT 1 FROM meta WHERE key='version'").fetchone() is not None

    @staticmethod
    def _file_rows(
        conn: sqlite3.Connection, file_paths: Optional[Collection[str]]
    ) -> Iterator[Any]:
        """Stream file rows: every one of them, or only those whose path is in `file_paths`."""
        select = "SELECT path, sha256, md5, size, state, file_id FROM files"
        if file_paths is None:
            yield from conn.execute(select)
            return
        paths = list(file_paths)
        for start in range(0, len(paths), _ROW_LOOKUP_CHUNK):
            chunk = paths[start : start + _ROW_LOOKUP_CHUNK]
            marks = ", ".join("?" * len(chunk))
            yield from conn.execute(f"{select} WHERE path IN ({marks})", chunk)

    def read(self, *, file_paths: Optional[Collection[str]] = None) -> Optional[dict[str, Any]]:
        """Return the journal state, or `None` before the first write.

        Every file row is materialised unless `file_paths` limits the read to those paths (an
        empty collection loads none), so a caller that touches a few rows of a huge journal is
        bounded by its own request instead of by the journal.
        """
        conn = self._db()
        with self._driver_errors("read"):
            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            if "version" not in meta:
                return None
            try:
                version = int(meta["version"])
                inflight = json.loads(meta.get("inflight", "null"))
            except (TypeError, ValueError, RecursionError):
                raise GofileError("INVALID_INPUT", "Job journal is corrupt") from None
            if version != 1:
                raise GofileError("INVALID_INPUT", "Invalid or unsupported job journal")
            directories = dict(conn.execute("SELECT path, folder_id FROM directories").fetchall())
            files: dict[str, dict[str, Any]] = {}
            for path, sha256, md5, size, state, file_id in self._file_rows(conn, file_paths):
                rec: dict[str, Any] = {
                    "sha256": sha256,
                    "md5": md5,
                    "size": size,
                    "state": state,
                }
                if file_id:
                    rec["id"] = file_id
                files[path] = rec
        return {
            "version": version,
            "backend": "sqlite",
            "binding": meta.get("binding", ""),
            "directories": directories,
            "files": files,
            "inflight": inflight,
        }

    def write(self, data: Mapping[str, Any]) -> None:
        """Store `data` in one transaction, leaving rows it does not mention untouched."""
        conn = self._db()
        try:
            directories = data["directories"]
            files = data["files"]
            if not isinstance(directories, Mapping) or not isinstance(files, Mapping):
                raise GofileError("SCHEMA_ERROR", "Job journal directories and files must be maps")
            meta = (str(data["version"]), str(data["binding"]), json.dumps(data.get("inflight")))
            rows = [
                (
                    p,
                    str(r.get("sha256", "")),
                    str(r.get("md5", "")),
                    int(r.get("size", 0)),
                    r["state"],
                    r.get("id"),
                )
                for p, r in files.items()
            ]
            directory_rows = list(directories.items())
        except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
            raise GofileError("INVALID_INPUT", "Job journal state is malformed") from None
        with self._driver_errors("write"), conn:
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('version', ?), ('binding', ?), ('inflight', ?)",
                meta,
            )
            conn.executemany(
                "INSERT OR REPLACE INTO directories(path, folder_id) VALUES(?, ?)",
                directory_rows,
            )
            conn.executemany(
                "INSERT OR REPLACE INTO files(path, sha256, md5, size, state, file_id) VALUES(?, ?, ?, ?, ?, ?)",
                rows,
            )

    def mark_inflight(self, inflight: object) -> None:
        """Record the current inflight marker."""
        conn = self._db()
        with self._driver_errors("update"), conn:
            self._encode_inflight(conn, inflight)

    def mark_directory(self, path: str, folder_id: str, inflight: object = None) -> None:
        """Record one directory mapping and the current inflight marker."""
        conn = self._db()
        with self._driver_errors("update"), conn:
            conn.execute(
                "INSERT OR REPLACE INTO directories(path, folder_id) VALUES(?, ?)",
                (path, folder_id),
            )
            self._encode_inflight(conn, inflight)

    def mark_file_done(self, path: str, file_id: str, inflight: object = None) -> None:
        """Mark one file done with its remote id and record the inflight marker."""
        conn = self._db()
        with self._driver_errors("update"), conn:
            conn.execute(
                "UPDATE files SET state='done', file_id=? WHERE path=?",
                (file_id, path),
            )
            self._encode_inflight(conn, inflight)


def _read_sqlite_summary(db_path: Path) -> dict[str, Any]:
    """Return journal counts without materialising a single file row.

    `gft job-status --summary` reads a ten-million-file journal with two aggregate queries
    instead of building ten million dictionaries.
    """
    if db_path.is_symlink():
        raise GofileError("UNSAFE_PATH", "Symlink journal rejected")
    conn: Optional[sqlite3.Connection] = None
    try:
        conn = sqlite3.connect(sqlite_readonly_uri(db_path), uri=True)
        meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        if meta.get("version") != "1":
            raise GofileError("INVALID_INPUT", "Invalid or unsupported job journal")
        states = {
            str(state): int(count)
            for state, count in conn.execute("SELECT state, COUNT(*) FROM files GROUP BY state")
        }
        directory_count = int(conn.execute("SELECT COUNT(*) FROM directories").fetchall()[0][0])
        return {
            "version": 1,
            "backend": "sqlite",
            "summary": True,
            "binding": meta.get("binding", ""),
            "directory_count": directory_count,
            "file_count": sum(states.values()),
            "states": states,
            "inflight": json.loads(meta.get("inflight", "null")),
        }
    except sqlite3.Error:
        raise GofileError("INVALID_INPUT", "Job journal is corrupt") from None
    except (TypeError, ValueError, RecursionError):
        # Malformed metadata (a non-JSON inflight marker).
        raise GofileError("INVALID_INPUT", "Job journal is corrupt") from None
    finally:
        if conn is not None:
            conn.close()


def _read_sqlite_snapshot(db_path: Path) -> dict[str, Any]:
    if db_path.is_symlink():
        raise GofileError("UNSAFE_PATH", "Symlink journal rejected")
    uri = sqlite_readonly_uri(db_path)
    conn: Optional[sqlite3.Connection] = None
    try:
        conn = sqlite3.connect(uri, uri=True)
        meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        if meta.get("version") != "1":
            raise GofileError("INVALID_INPUT", "Invalid or unsupported job journal")
        directories = dict(conn.execute("SELECT path, folder_id FROM directories").fetchall())
        files: dict[str, dict[str, Any]] = {}
        for path, sha256, md5, size, state, file_id in conn.execute(
            "SELECT path, sha256, md5, size, state, file_id FROM files"
        ):
            rec: dict[str, Any] = {"sha256": sha256, "md5": md5, "size": size, "state": state}
            if file_id:
                rec["id"] = file_id
            files[path] = rec
        return {
            "version": 1,
            "backend": "sqlite",
            "binding": meta.get("binding", ""),
            "directories": directories,
            "files": files,
            "inflight": json.loads(meta.get("inflight", "null")),
        }
    except sqlite3.Error:
        raise GofileError("INVALID_INPUT", "Job journal is corrupt") from None
    except (TypeError, ValueError, RecursionError):
        # Malformed metadata (a non-numeric version or non-JSON inflight marker).
        raise GofileError("INVALID_INPUT", "Job journal is corrupt") from None
    finally:
        if conn is not None:
            conn.close()
