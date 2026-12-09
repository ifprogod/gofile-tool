"""Operator-owned boundaries, independent of the optional MCP SDK.

Roots must be private, stable directories. These checks are defense in depth,
not a sandbox against a malicious local process replacing filesystem entries.
"""

import json
import os
import re
from pathlib import Path
from typing import Any, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component
from gofile_tool.filesystem.source import open_source
from gofile_tool.jobs.journal import MAX_JOURNAL, sqlite_readonly_uri

_QUEUE_JOB_ID = re.compile(r"^[0-9a-f]{32}$")
_QUEUE_STATUSES = ("queued", "running", "done", "failed", "interrupted", "cancelled")
MAX_SUMMARY_JOBS = 1_000_000


def allowed_path(root: Path, relative: str) -> Path:
    """Accept portable relative components only, never symlink traversal."""
    path = root
    if relative != ".":
        for part in relative.split("/"):
            path = path / component(part)
    if any(item.is_symlink() for item in (path, *path.parents)):
        raise GofileError("UNSAFE_PATH", "Symlink paths are not permitted")
    resolved = path.resolve()
    if root != resolved and root not in resolved.parents:
        raise GofileError("UNSAFE_PATH", "Path is outside the configured root")
    return path


def configured_root(value: Union[str, os.PathLike[str]]) -> Path:
    """Return the dedicated existing root directory for `value`, or reject it."""
    root = Path(os.path.normpath(Path(value).absolute()))
    root = allowed_path(root, ".")
    if not root.is_dir() or root == root.parent:
        raise GofileError("INVALID_INPUT", "A dedicated existing directory is required")
    return root


def _read_snapshot(journal: Path) -> dict[str, Any]:
    with open_source(journal) as stream:
        raw = stream.read(MAX_JOURNAL + 1)
    if len(raw) > MAX_JOURNAL:
        raise GofileError("INVALID_INPUT", "Journal exceeds size limit")
    try:
        state = json.loads(raw)
    except (ValueError, RecursionError):
        raise GofileError("INVALID_INPUT", "Invalid job snapshot") from None
    if not isinstance(state, dict) or state.get("version") != 1:
        raise GofileError("INVALID_INPUT", "Invalid job snapshot")
    return state


def _queue_status(state: dict[str, Any]) -> str:
    status = state.get("status")
    if state.get("kind") != "download-queue" or status not in _QUEUE_STATUSES:
        raise GofileError("INVALID_INPUT", "Invalid job snapshot")
    return str(status)


def _summarize_queue_statuses(statuses: list[str]) -> dict[str, Union[int, bool]]:
    return {
        "version": 1,
        "total": len(statuses),
        "completed": statuses.count("done"),
        "pending": sum(s in ("queued", "running") for s in statuses),
        "uncertain_mutation": False,
    }


def _sqlite_summary(sqlite_path: Path) -> dict[str, Union[int, bool]]:
    import sqlite3

    if sqlite_path.is_symlink():
        raise GofileError("UNSAFE_PATH", "Symlink journal rejected")
    try:
        conn = sqlite3.connect(sqlite_readonly_uri(sqlite_path), uri=True, timeout=5.0)
        try:
            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            if json.loads(meta["version"]) != 1:
                raise ValueError
            inflight = json.loads(meta.get("inflight", "null"))
            rows = conn.execute("SELECT state, COUNT(*) FROM files GROUP BY state").fetchall()
        finally:
            conn.close()
    except (sqlite3.Error, ValueError, KeyError, TypeError):
        raise GofileError("INVALID_INPUT", "Invalid job snapshot") from None
    counts = {str(k): int(v) for k, v in rows}
    if set(counts) - {"pending", "done"}:
        raise GofileError("INVALID_INPUT", "Invalid job snapshot")
    done = counts.get("done", 0)
    pending = counts.get("pending", 0)
    return {
        "version": 1,
        "total": done + pending,
        "completed": done,
        "pending": pending,
        "uncertain_mutation": inflight is not None,
    }


def journal_summary(directory: Path) -> dict[str, Union[int, bool]]:
    """Read an atomic journal (JSON or SQLite WAL) or download-queue snapshot without creating locks."""
    sqlite_journal = directory / "state.sqlite3"
    if sqlite_journal.exists():
        return _sqlite_summary(sqlite_journal)
    journal = directory / "state.part.json"
    if not journal.is_file():
        matched: list[Path] = []
        for entry in directory.iterdir():
            if _QUEUE_JOB_ID.fullmatch(entry.name) and not entry.is_symlink() and entry.is_dir():
                matched.append(entry)
                if len(matched) > MAX_SUMMARY_JOBS:
                    raise GofileError("INVALID_INPUT", "Journal exceeds size limit")
        if not matched:
            raise GofileError("NOT_FOUND", "No job journal found")
        job_dirs = sorted(matched)
        statuses = []
        for job_dir in job_dirs:
            snap = job_dir / "state.part.json"
            if not snap.is_file():
                raise GofileError("NOT_FOUND", "No job journal found")
            statuses.append(_queue_status(_read_snapshot(snap)))
        return _summarize_queue_statuses(statuses)
    state = _read_snapshot(journal)
    if state.get("kind") == "download-queue":
        return _summarize_queue_statuses([_queue_status(state)])
    try:
        files = state["files"]
        if not isinstance(files, dict):
            raise ValueError
        statuses = [item["state"] for item in files.values()]
        if any(value not in ("pending", "done") for value in statuses):
            raise ValueError
        return {
            "version": 1,
            "total": len(files),
            "completed": statuses.count("done"),
            "pending": statuses.count("pending"),
            "uncertain_mutation": state.get("inflight") is not None,
        }
    except (ValueError, KeyError, TypeError):
        raise GofileError("INVALID_INPUT", "Invalid job snapshot") from None
