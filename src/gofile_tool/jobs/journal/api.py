"""Journal backend selection and job status summary."""

import os
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.source import open_source

from .json import MAX_JOURNAL, Journal, _decode_journal
from .sqlite import SQLiteJournal, _read_sqlite_snapshot, _read_sqlite_summary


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


def _summarize_state(state: dict[str, Any]) -> dict[str, Any]:
    """Reduce a decoded JSON snapshot to the same counts the SQLite summary reports.

    The JSON backend has no partial read, so its snapshot (capped at `MAX_JOURNAL`) is decoded
    first; a snapshot whose ledger is not a map of records is corrupt, not empty.
    """
    files = state.get("files")
    directories = state.get("directories")
    if not isinstance(files, dict) or not isinstance(directories, dict):
        raise GofileError("INVALID_INPUT", "Job journal is corrupt")
    states: dict[str, int] = {}
    for record in files.values():
        if not isinstance(record, dict) or not isinstance(record.get("state"), str):
            raise GofileError("INVALID_INPUT", "Job journal is corrupt")
        name = str(record["state"])
        states[name] = states.get(name, 0) + 1
    return {
        "version": state.get("version"),
        "backend": state.get("backend", "json"),
        "summary": True,
        "binding": state.get("binding", ""),
        "directory_count": len(directories),
        "file_count": len(files),
        "states": states,
        "inflight": state.get("inflight"),
    }


def job_status(
    directory: Optional[Union[str, os.PathLike[str]]], *, summary: bool = False
) -> dict[str, Any]:
    """Read an atomic journal snapshot (JSON or SQLite WAL) without taking the writer lock.

    With `summary`, report counts only: the SQLite backend answers with aggregate queries and
    never materialises a file row, so even a ten-million-file journal stays inspectable.
    """
    if not directory:
        raise GofileError("INVALID_INPUT", "An existing --job-dir is required")
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise GofileError("INVALID_INPUT", "An existing --job-dir is required")
    sqlite_path = root / "state.sqlite3"
    if sqlite_path.is_file():
        if summary:
            return _read_sqlite_summary(sqlite_path)
        return _read_sqlite_snapshot(sqlite_path)
    snapshot = root / "state.part.json"
    if not snapshot.is_file():
        raise GofileError("NOT_FOUND", "No job journal found")
    with open_source(snapshot) as stream:
        raw = stream.read(MAX_JOURNAL + 1)
    state = _decode_journal(raw)
    if summary:
        return _summarize_state(state)
    return state
