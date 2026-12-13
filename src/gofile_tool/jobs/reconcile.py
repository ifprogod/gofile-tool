"""Safe reconciliation for interrupted (`inflight`) recursive upload journals."""

import contextlib
import os
import shutil
import sqlite3
import time
from pathlib import Path, PurePosixPath
from typing import Any, Optional, Protocol, Union, cast

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.jobs.journal import SQLiteJournal, open_journal


class _ReconcileClient(Protocol):
    deadline: float

    def require_owner(self) -> None:
        """Raise `AUTH_REQUIRED` unless the client holds an owner token."""
        ...

    def info(
        self, code: str, *, page: int = 1, page_size: int = 1000, _end: float
    ) -> dict[str, Any]:
        """Return one page of the folder listing for `code`."""
        ...


MAX_RECONCILE_PAGES = 1_000_000


def _list_folder_children(
    client: _ReconcileClient, folder_id: str, end: float
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    page = 1
    while True:
        resp = client.info(normalize_code(folder_id), page=page, page_size=1000, _end=end)
        data = resp.get("data") or {}
        children = data.get("children") or {}
        values = children.values() if isinstance(children, dict) else children
        fresh = 0
        for child in values:
            cid = child.get("id")
            if isinstance(cid, str) and cid not in seen:
                seen.add(cid)
                items.append(child)
                fresh += 1
        meta = resp.get("metadata") or {}
        if (
            meta.get("hasNextPage") is False
            or fresh == 0
            or len(children) < 1000
            or page >= MAX_RECONCILE_PAGES
        ):
            break
        page += 1
    return items


def _backup_sqlite(journal: SQLiteJournal, destination: Path) -> None:
    """Copy a consistent SQLite snapshot, including commits still held in the WAL.

    Copying only the main database file can omit the newest commits (WAL checkpoints lazily) or
    catch a checkpoint mid-write, so the copy taken in case reconciliation was wrong could be stale
    or torn.
    """
    source = journal.conn
    if source is None:
        raise GofileError("INTERNAL_ERROR", "SQLite journal connection is not open")
    try:
        target = sqlite3.connect(str(destination))
    except sqlite3.Error as exc:
        raise GofileError("FILESYSTEM_ERROR", f"Cannot back up SQLite job journal: {exc}") from None
    try:
        source.backup(target)
    except sqlite3.Error as exc:
        # A failed backup must not leave an empty file that looks like a snapshot.
        with contextlib.suppress(OSError):
            destination.unlink()
        raise GofileError("FILESYSTEM_ERROR", f"Cannot back up SQLite job journal: {exc}") from None
    finally:
        target.close()
    os.chmod(destination, 0o600)


def reconcile_upload_job(
    client: _ReconcileClient,
    job_dir: Optional[Union[str, os.PathLike[str]]],
    *,
    apply: bool = False,
    _end: Optional[float] = None,
) -> dict[str, Any]:
    """Reconcile uncertain `inflight` upload/mkdir markers against live Gofile metadata."""
    client.require_owner()
    if not job_dir:
        raise GofileError("INVALID_INPUT", "An existing --job-dir is required")
    root = Path(job_dir)
    if root.is_symlink() or not root.is_dir():
        raise GofileError("INVALID_INPUT", "An existing --job-dir is required")
    end = _end if _end is not None else time.monotonic() + client.deadline

    with open_journal(root) as journal:
        # The SQLite backend is read in two bounded steps (markers first, then the rows they
        # name) so reconciling a ten-million-file journal never loads the whole ledger; the JSON
        # backend has no partial read and is decoded as one document.
        if isinstance(journal, SQLiteJournal):
            state = journal.read(file_paths=())
        else:
            state = journal.read()
        if state is None:
            raise GofileError("NOT_FOUND", "No job journal found")
        raw_inflight = state.get("inflight")
        if not raw_inflight:
            return {
                "reconciled": True,
                "applied": False,
                "actions": [],
                "reason": "No inflight mutations present",
            }
        entries = raw_inflight if isinstance(raw_inflight, list) else [raw_inflight]
        if isinstance(journal, SQLiteJournal):
            wanted = {
                str(entry["path"])
                for entry in entries
                if isinstance(entry, dict) and isinstance(entry.get("path"), str)
            }
            # The journal is locked and was readable a moment ago, so this read cannot be empty.
            state = cast(dict[str, Any], journal.read(file_paths=wanted))
        directories = state.get("directories")
        files = state.get("files")
        if not isinstance(directories, dict) or not isinstance(files, dict):
            # A hand-edited or foreign journal must be reported, not crash the
            # reconciler with an AttributeError on a non-mapping.
            raise GofileError("SCHEMA_ERROR", "Job journal has malformed directory or file maps")
        folder_cache: dict[str, list[dict[str, Any]]] = {}
        actions: list[dict[str, Any]] = []

        for entry in entries:
            if not isinstance(entry, dict):
                raise GofileError("INVALID_INPUT", "Malformed inflight record in journal")
            kind = entry.get("kind")
            rel_path = entry.get("path")
            if not isinstance(rel_path, str) or not rel_path:
                raise GofileError("INVALID_INPUT", "Malformed inflight path in journal")
            parent_rel = str(PurePosixPath(rel_path).parent)
            if parent_rel == ".":
                parent_rel = ""
            leaf = PurePosixPath(rel_path).name
            parent_id = directories.get(parent_rel)
            if not isinstance(parent_id, str) or not parent_id:
                raise GofileError(
                    "PARTIAL_FAILURE",
                    f"Parent directory '{parent_rel}' has no recorded remote ID",
                )
            if parent_id not in folder_cache:
                folder_cache[parent_id] = _list_folder_children(client, parent_id, end)
            siblings = folder_cache[parent_id]

            if kind == "upload":
                fmeta = files.get(rel_path)
                if not isinstance(fmeta, dict):
                    raise GofileError("INVALID_INPUT", f"Missing file record for '{rel_path}'")
                matches = [
                    c
                    for c in siblings
                    if c.get("type") == "file"
                    and c.get("name") == leaf
                    and c.get("size") == fmeta.get("size")
                    and (c.get("md5") or "").lower() == (fmeta.get("md5") or "").lower()
                ]
                if len(matches) == 1:
                    remote_id = normalize_code(matches[0]["id"])
                    actions.append(
                        {
                            "kind": "upload",
                            "path": rel_path,
                            "resolution": "confirmed_done",
                            "id": remote_id,
                        }
                    )
                    if apply:
                        files[rel_path]["state"] = "done"
                        files[rel_path]["id"] = remote_id
                elif len(matches) == 0:
                    actions.append(
                        {
                            "kind": "upload",
                            "path": rel_path,
                            "resolution": "absent_reset_pending",
                            "id": None,
                        }
                    )
                    if apply:
                        files[rel_path]["state"] = "pending"
                        files[rel_path].pop("id", None)
                else:
                    raise GofileError(
                        "PARTIAL_FAILURE",
                        f"Ambiguous remote state: {len(matches)} matching files found for '{rel_path}'",
                    )
            elif kind == "mkdir":
                matches = [
                    c for c in siblings if c.get("type") == "folder" and c.get("name") == leaf
                ]
                if len(matches) == 1:
                    remote_id = normalize_code(matches[0]["id"])
                    actions.append(
                        {
                            "kind": "mkdir",
                            "path": rel_path,
                            "resolution": "confirmed_folder",
                            "id": remote_id,
                        }
                    )
                    if apply:
                        directories[rel_path] = remote_id
                elif len(matches) == 0:
                    actions.append(
                        {
                            "kind": "mkdir",
                            "path": rel_path,
                            "resolution": "absent_folder",
                            "id": None,
                        }
                    )
                else:
                    raise GofileError(
                        "PARTIAL_FAILURE",
                        f"Ambiguous remote state: {len(matches)} folders named '{leaf}'",
                    )
            else:
                raise GofileError("INVALID_INPUT", f"Unsupported inflight kind: {kind!r}")

        backup_path: Optional[str] = None
        if apply:
            ts = int(time.time())
            json_file = root / "state.part.json"
            if isinstance(journal, SQLiteJournal):
                bak = root / f"state.sqlite3.bak.{ts}"
                _backup_sqlite(journal, bak)
                backup_path = str(bak)
            elif json_file.is_file():
                bak = root / f"state.part.json.bak.{ts}"
                shutil.copy2(json_file, bak)
                backup_path = str(bak)
            state["inflight"] = None
            journal.write(state)

        result: dict[str, Any] = {
            "reconciled": True,
            "applied": apply,
            "actions": actions,
        }
        if backup_path:
            result["backup"] = backup_path
        return result
