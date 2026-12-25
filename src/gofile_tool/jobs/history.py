"""Read-only upload history index: `(size, digest)` → remote content id.

The three existing stores each answer a different question: `gft dedup` asks the *server* what is
duplicated inside one folder right now, the `--hash-cache` SQLite file only remembers local
digests, and a job journal knows the remote id of the files one job uploaded. None of them
answers "have I uploaded exactly these bytes before, which job did it, and what is the content id
now" — so this module reads every journal below a root, without taking a writer lock, and joins
them into one query.

Reading is strictly non-mutating: SQLite journals are opened `mode=ro`, JSON snapshots are only
decoded, symlinked journals are ignored, corrupt or unreadable journals are reported as skipped
instead of failing the query, and the walk is depth-limited.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError

SQLITE_JOURNAL = "state.sqlite3"
JSON_JOURNAL = "state.part.json"
_MAX_DEPTH = 4
DEFAULT_LIMIT = 50
HEX_LENGTHS = {"sha256": 64, "md5": 32}
# Directories that never hold job journals and can be large enough to make the walk expensive.
_SKIP_DIRS = frozenset(
    {
        ".git",
        ".mypy_cache",
        ".ruff_cache",
        ".venv",
        "__pycache__",
        "node_modules",
        "venv",
    }
)
_COLUMNS = "path, sha256, md5, size, state, file_id"


def _digest(path: Path) -> tuple[dict[str, str], int]:
    """Return both digests and the byte count for one local file in a single pass."""
    sha, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
            md5.update(chunk)
            size += len(chunk)
    return {"sha256": sha.hexdigest(), "md5": md5.hexdigest()}, size


def _hex_argument(name: str, value: str | None) -> str | None:
    """Validate one digest argument, so a short or non-hex value is a usage error."""
    if value is None:
        return None
    text = value.strip().lower()
    expected = HEX_LENGTHS[name]
    if len(text) != expected or any(char not in "0123456789abcdef" for char in text):
        raise GofileError("INVALID_INPUT", f"--{name} must be {expected} hex characters")
    return text


def _target_query(target: str | os.PathLike[str]) -> dict[str, Any]:
    """Hash one local file into a query fragment, refusing anything but a regular file."""
    path = Path(target)
    if path.is_symlink() or not path.is_file():
        raise GofileError("INVALID_INPUT", "Target must be an existing regular file")
    digests, measured = _digest(path)
    return {
        "sha256": digests["sha256"],
        "md5": digests["md5"],
        "size": measured,
        "source": str(path),
    }


def _resolve_query(
    target: str | os.PathLike[str] | None,
    size: int | None,
    sha256: str | None,
    md5: str | None,
) -> dict[str, Any]:
    """Turn the target file and the explicit flags into one validated query."""
    if size is not None and size < 0:
        raise GofileError("INVALID_INPUT", "--size must not be negative")
    query: dict[str, Any] = {
        "size": size,
        "sha256": _hex_argument("sha256", sha256),
        "md5": _hex_argument("md5", md5),
    }
    if target is not None:
        # An explicit flag still wins, so a caller can look up one digest of the file only.
        hashed = _target_query(target)
        query["sha256"] = query["sha256"] or hashed["sha256"]
        query["md5"] = query["md5"] or hashed["md5"]
        query["size"] = size if size is not None else hashed["size"]
        query["source"] = hashed["source"]
    if query["size"] is None and query["sha256"] is None and query["md5"] is None:
        raise GofileError(
            "INVALID_INPUT", "Pass a FILE or at least one of --size, --sha256, and --md5"
        )
    return query


def _journals(root: Path, max_depth: int) -> list[tuple[Path, str, float]]:
    """Return `(directory, backend, mtime)` for every journal below `root`, newest first."""
    found: list[tuple[Path, str, float]] = []
    root_depth = len(root.parts)
    for current, directories, files in os.walk(root, followlinks=False):
        here = Path(current)
        directories[:] = sorted(
            name
            for name in directories
            if name not in _SKIP_DIRS and not (here / name).is_symlink()
        )
        if len(here.parts) - root_depth >= max_depth:
            directories.clear()
        for name, backend in ((SQLITE_JOURNAL, "sqlite"), (JSON_JOURNAL, "json")):
            candidate = here / name
            if name in files and not candidate.is_symlink() and candidate.is_file():
                found.append((here, backend, candidate.stat().st_mtime))
    return sorted(found, key=lambda item: (-item[2], str(item[0])))


def _connect_readonly(db_path: Path) -> sqlite3.Connection:
    """Open a journal read-only, falling back to `immutable` for a locked WAL directory."""
    try:
        return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.OperationalError:
        return sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True, timeout=5.0)


def _where(query: dict[str, Any]) -> tuple[str, list[Any]]:
    """Build the parameterised predicate shared by the SQLite and JSON readers."""
    clauses: list[str] = []
    args: list[Any] = []
    for column in ("size", "sha256", "md5"):
        if query[column] is not None:
            clauses.append(f"{column} = ?" if column == "size" else f"lower({column}) = ?")
            args.append(query[column])
    return " AND ".join(clauses), args


def _sqlite_matches(
    directory: Path, predicate: str, args: list[Any], remaining: int
) -> list[dict[str, Any]]:
    """Return up to `remaining` rows from one SQLite journal."""
    connection = _connect_readonly(directory / SQLITE_JOURNAL)
    try:
        # The predicate is built only from the fixed column list in `_COLUMNS`/`_where`; every
        # value is passed as a bound parameter, so no caller text reaches the statement.
        statement = f"SELECT {_COLUMNS} FROM files WHERE {predicate} ORDER BY path LIMIT ?"  # nosec B608
        rows = connection.execute(statement, (*args, remaining)).fetchall()
    finally:
        connection.close()
    return [
        {
            "journal": str(directory),
            "backend": "sqlite",
            "path": row[0],
            "sha256": row[1],
            "md5": row[2],
            "size": row[3],
            "state": row[4],
            "file_id": row[5],
        }
        for row in rows
    ]


def _json_matches(directory: Path, query: dict[str, Any], remaining: int) -> list[dict[str, Any]]:
    """Return up to `remaining` matches from one atomic JSON journal snapshot."""
    from gofile_tool.jobs.journal.json import _decode_journal

    state = _decode_journal((directory / JSON_JOURNAL).read_bytes())
    records = state.get("files")
    if not isinstance(records, dict):
        raise GofileError("INVALID_INPUT", "Job journal is corrupt")
    matches: list[dict[str, Any]] = []
    for path, record in sorted(records.items()):
        if not isinstance(record, dict):
            raise GofileError("INVALID_INPUT", "Job journal is corrupt")
        if any(
            query[column] is not None and str(record.get(column)).lower() != str(query[column])
            for column in ("size", "sha256", "md5")
        ):
            continue
        matches.append(
            {
                "journal": str(directory),
                "backend": "json",
                "path": path,
                "sha256": record.get("sha256"),
                "md5": record.get("md5"),
                "size": record.get("size"),
                "state": record.get("state"),
                "file_id": record.get("id"),
            }
        )
        if len(matches) >= remaining:
            break
    return matches


def _summarize_sqlite(directory: Path) -> dict[str, Any]:
    """Count one SQLite journal by state without loading a file row."""
    connection = _connect_readonly(directory / SQLITE_JOURNAL)
    try:
        rows = connection.execute("SELECT state, COUNT(*) FROM files GROUP BY state").fetchall()
    finally:
        connection.close()
    return {
        "states": {str(row[0]): int(row[1]) for row in rows},
        "file_count": sum(r[1] for r in rows),
    }


def _summarize_json(directory: Path) -> dict[str, Any]:
    """Count one atomic JSON journal by state from its decoded snapshot."""
    from gofile_tool.jobs.journal.json import _decode_journal

    records = _decode_journal((directory / JSON_JOURNAL).read_bytes()).get("files")
    if not isinstance(records, dict):
        raise GofileError("INVALID_INPUT", "Job journal is corrupt")
    states: dict[str, int] = {}
    for record in records.values():
        if not isinstance(record, dict):
            raise GofileError("INVALID_INPUT", "Job journal is corrupt")
        name = str(record.get("state"))
        states[name] = states.get(name, 0) + 1
    return {"states": states, "file_count": len(records)}


def journal_summary(
    root: str | os.PathLike[str] = ".", *, max_depth: int = _MAX_DEPTH
) -> dict[str, Any]:
    """Summarize every job journal below `root` by state, read-only, newest first.

    This is the read side the local dashboard needs: counts per journal, no file rows, no
    writer lock, and the same skip-not-fail rule as `lookup_uploads`.
    """
    base = _check_request(1, max_depth, root)
    journals: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for directory, backend, mtime in _journals(base, max_depth):
        try:
            counted = (
                _summarize_sqlite(directory) if backend == "sqlite" else _summarize_json(directory)
            )
        except (sqlite3.Error, OSError, GofileError) as error:
            skipped.append({"journal": _describe(directory, backend), "reason": str(error)})
            continue
        journals.append(
            {
                "journal": _describe(directory, backend),
                "backend": backend,
                "journal_mtime": _iso(mtime),
                **counted,
            }
        )
    return {"root": str(base), "journals": journals, "journals_skipped": skipped}


def _describe(directory: Path, backend: str) -> str:
    return (directory / (SQLITE_JOURNAL if backend == "sqlite" else JSON_JOURNAL)).as_posix()


def _check_request(limit: int, max_depth: int, root: str | os.PathLike[str]) -> Path:
    """Validate the scan bounds and the root directory before any journal is opened."""
    if limit < 1:
        raise GofileError("INVALID_INPUT", "--limit must be at least 1")
    if max_depth < 1:
        raise GofileError("INVALID_INPUT", "--max-depth must be at least 1")
    base = Path(root)
    if base.is_symlink() or not base.is_dir():
        raise GofileError("INVALID_INPUT", "An existing directory is required for --root")
    return base


def _read_journal(
    directory: Path,
    backend: str,
    predicate: str,
    arguments: list[Any],
    query: dict[str, Any],
    remaining: int,
) -> list[dict[str, Any]]:
    """Read one journal with its own backend, so the scan loop stays one branch."""
    if backend == "sqlite":
        return _sqlite_matches(directory, predicate, arguments, remaining)
    return _json_matches(directory, query, remaining)


def _scan(
    base: Path, query: dict[str, Any], limit: int, max_depth: int
) -> tuple[list[dict[str, Any]], list[dict[str, str]], int]:
    """Walk the journals newest first and collect matches until `limit` is reached."""
    predicate, arguments = _where(query)
    matches: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    scanned = 0
    for directory, backend, mtime in _journals(base, max_depth):
        remaining = limit - len(matches)
        if remaining <= 0:
            break
        scanned += 1
        try:
            found = _read_journal(directory, backend, predicate, arguments, query, remaining)
        except (sqlite3.Error, OSError, GofileError) as error:
            skipped.append({"journal": _describe(directory, backend), "reason": str(error)})
            continue
        matches.extend({**entry, "journal_mtime": mtime} for entry in found)
    return matches, skipped, scanned


def _iso(epoch: float) -> str:
    """Render a journal modification time in UTC, so reports diff and sort predictably."""
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def lookup_uploads(
    root: str | os.PathLike[str] = ".",
    *,
    target: str | os.PathLike[str] | None = None,
    size: int | None = None,
    sha256: str | None = None,
    md5: str | None = None,
    limit: int = DEFAULT_LIMIT,
    max_depth: int = _MAX_DEPTH,
) -> dict[str, Any]:
    """Join every job journal below `root` and return the entries matching the query.

    `target` hashes one local file and queries with its size and both digests; explicit flags
    narrow that query or stand alone. Results are ordered newest journal first, carry the journal
    path and backend, and stop at `limit` with `truncated` set.
    """
    base = _check_request(limit, max_depth, root)
    query = _resolve_query(target, size, sha256, md5)
    matches, skipped, scanned = _scan(base, query, limit, max_depth)
    return {
        "root": str(base),
        "query": query,
        "journals_scanned": scanned,
        "journals_skipped": skipped,
        "matches": [{**match, "journal_mtime": _iso(match["journal_mtime"])} for match in matches],
        "count": len(matches),
        "truncated": len(matches) >= limit,
    }
