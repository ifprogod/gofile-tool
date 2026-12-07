"""Bounded atomic JSON & SQLite-WAL job journals, protected by SafeStore process locks."""

import contextlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional, Union
from urllib.parse import quote

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.source import open_source
from gofile_tool.filesystem.store import SafeStore

MAX_JOURNAL = 512 * 1024 * 1024
JOURNAL_BACKENDS = ("json", "sqlite")


def sqlite_readonly_uri(db_path: Path) -> str:
    """Build a read-only SQLite URI that survives `?`, `#`, `%`, and spaces in the path."""
    return f"file:{quote(db_path.as_posix(), safe='/:')}?mode=ro"


def _decode_journal(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_JOURNAL:
        raise GofileError("INVALID_INPUT", "Job journal exceeds size limit")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise GofileError("INVALID_INPUT", "Job journal is corrupt") from None
    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int
        or data.get("version") != 1
    ):
        raise GofileError("INVALID_INPUT", "Invalid or unsupported job journal")
    return data


class Journal:
    """Atomic JSON journal (default v1 format, scaled up to 128 MiB)."""

    def __init__(self, directory: Union[str, os.PathLike[str]]) -> None:
        self.store = SafeStore(directory, {"name": "state"})

    def __enter__(self) -> "Journal":
        self.store.__enter__()
        return self

    def __exit__(self, *args: object) -> None:
        self.store.__exit__(*args)

    def read(self) -> Optional[dict[str, Any]]:
        try:
            with self.store.open(".part.json") as stream:
                raw = stream.read(MAX_JOURNAL + 1)
        except FileNotFoundError:
            return None
        return _decode_journal(raw)

    def write(self, data: object) -> None:
        try:
            encoded = json.dumps(data).encode()
        except (TypeError, ValueError, RecursionError):
            raise GofileError("INVALID_INPUT", "Job journal is not JSON-serializable") from None
        if len(encoded) > MAX_JOURNAL:
            raise GofileError("INVALID_INPUT", "Job journal exceeds size limit")
        self.store.write_manifest(data)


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

    def read(self) -> Optional[dict[str, Any]]:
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
            for path, sha256, md5, size, state, file_id in conn.execute(
                "SELECT path, sha256, md5, size, state, file_id FROM files"
            ):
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
        conn = self._db()
        with self._driver_errors("update"), conn:
            self._encode_inflight(conn, inflight)

    def mark_directory(self, path: str, folder_id: str, inflight: object = None) -> None:
        conn = self._db()
        with self._driver_errors("update"), conn:
            conn.execute(
                "INSERT OR REPLACE INTO directories(path, folder_id) VALUES(?, ?)",
                (path, folder_id),
            )
            self._encode_inflight(conn, inflight)

    def mark_file_done(self, path: str, file_id: str, inflight: object = None) -> None:
        conn = self._db()
        with self._driver_errors("update"), conn:
            conn.execute(
                "UPDATE files SET state='done', file_id=? WHERE path=?",
                (file_id, path),
            )
            self._encode_inflight(conn, inflight)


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


def open_journal(
    directory: Union[str, os.PathLike[str]], backend: str = "json"
) -> Union[Journal, SQLiteJournal]:
    root = Path(directory)
    if (root / "state.sqlite3").is_file() or backend == "sqlite":
        return SQLiteJournal(directory)
    if backend != "json":
        raise GofileError("INVALID_INPUT", "Journal backend must be json or sqlite")
    return Journal(directory)


def job_status(directory: Optional[Union[str, os.PathLike[str]]]) -> dict[str, Any]:
    """Read an atomic journal snapshot (JSON or SQLite WAL) without taking the writer lock."""
    if not directory:
        raise GofileError("INVALID_INPUT", "An existing --job-dir is required")
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise GofileError("INVALID_INPUT", "An existing --job-dir is required")
    sqlite_path = root / "state.sqlite3"
    if sqlite_path.is_file():
        return _read_sqlite_snapshot(sqlite_path)
    snapshot = root / "state.part.json"
    if not snapshot.is_file():
        raise GofileError("NOT_FOUND", "No job journal found")
    with open_source(snapshot) as stream:
        raw = stream.read(MAX_JOURNAL + 1)
    return _decode_journal(raw)
