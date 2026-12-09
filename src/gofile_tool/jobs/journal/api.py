"""Journal backend selection and job status summary."""

import os
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.source import open_source

from .json import MAX_JOURNAL, Journal, _decode_journal
from .sqlite import SQLiteJournal, _read_sqlite_snapshot


def open_journal(
    directory: Union[str, os.PathLike[str]], backend: str = "json"
) -> Union[Journal, SQLiteJournal]:
    """Open the journal in `directory` with its existing backend, or the requested one."""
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
