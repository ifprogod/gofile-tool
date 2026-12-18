"""Remote tree indexing and destination-collision handling."""

import threading
import unicodedata
from collections.abc import Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from typing import Any, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import NameGuard, normalize_code, safe_destination

MAX_SYNC_PAGES = 1_000_000


_SYNC_TEMP_SUFFIXES = ("", ".part", ".part.json", ".part.gftseg")


_DUPLICATE_WARNING_LIMIT = 20


def _fold_path(path: Path) -> str:
    """Fold a destination the way a case-insensitive filesystem compares names."""
    return unicodedata.normalize("NFC", str(path)).casefold()


def _reject_colliding_destinations(out_root: Path, files: Sequence[Mapping[str, Any]]) -> None:
    """Fail before any download when two remote files cannot share one local tree.

    Several entries with exactly the same path are fine; they are resolved by
    `_resolve_duplicate_destinations`. Names that differ only by case, an entry that is a file where
    another needs a directory, and a file whose name equals the temporary name another download
    reserves stay ambiguous: they fail here instead of letting one worker win the destination lock
    and reporting the other as a transient `BUSY` partial failure.
    """
    plain: dict[str, str] = {}
    temporaries: dict[str, str] = {}
    directories: set[str] = set()
    for f in files:
        dst = safe_destination(out_root, f)
        exact = str(dst)
        parent = dst.parent
        while parent != out_root:
            key = _fold_path(parent)
            if key in plain or key in temporaries:
                raise GofileError("COLLISION", f"Remote files collide at {parent}")
            directories.add(key)
            parent = parent.parent
        key = _fold_path(dst)
        if key in directories or key in temporaries:
            raise GofileError("COLLISION", f"Remote files collide at {dst}")
        previous = plain.get(key)
        if previous is not None:
            if previous != exact:
                raise GofileError("COLLISION", f"Remote files collide at {dst}")
            # An exact duplicate already reserved its own temporary names.
            continue
        plain[key] = exact
        for suffix in _SYNC_TEMP_SUFFIXES[1:]:
            tkey = key + suffix
            if tkey in directories or tkey in plain:
                raise GofileError("COLLISION", f"Remote files collide at {dst}")
            temporaries[tkey] = exact + suffix


def _create_time(entry: Mapping[str, Any]) -> float:
    """Return a remote ``createTime`` as a number, or 0 when it is unusable."""
    raw = entry.get("createTime")
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw)
        except ValueError:
            return 0.0
    return 0.0


def _resolve_duplicate_destinations(
    out_root: Path, files: Sequence[dict[str, Any]], client: Any = None
) -> tuple[list[dict[str, Any]], int]:
    """Keep the newest remote entry per local path and report the older ones.

    Gofile allows several objects with one name in a folder, so a pull has to choose: the newest
    `createTime` wins (ties go to the last listing entry) and every skipped duplicate is reported
    through the client's warning sink.
    """
    groups: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for index, f in enumerate(files):
        groups.setdefault(str(safe_destination(out_root, f)), []).append((index, f))
    sink = getattr(client, "warnings", None)
    warnings: list[str] = sink if isinstance(sink, list) else []
    kept: list[tuple[int, dict[str, Any]]] = []
    skipped = 0
    for entries in groups.values():
        if len(entries) == 1:
            kept.append(entries[0])
            continue
        winner = max(entries, key=lambda pair: (_create_time(pair[1]), pair[0]))
        kept.append(winner)
        for index, f in entries:
            if index == winner[0]:
                continue
            skipped += 1
            if skipped <= _DUPLICATE_WARNING_LIMIT:
                rel = PurePosixPath(*f.get("_parts", []), f["name"])
                warnings.append(f"Skipped older remote duplicate of {rel}: id {f.get('id')!r}")
            elif skipped == _DUPLICATE_WARNING_LIMIT + 1:
                warnings.append(
                    "Further duplicate remote entries are omitted from this warning list"
                )
    kept.sort(key=lambda pair: pair[0])
    return [f for _, f in kept], skipped


def _index_remote_tree(
    client: Any,
    root_folder_id: str,
    end: float,
    password: Optional[str] = None,
    *,
    index_workers: int = 8,
) -> tuple[dict[str, str], dict[str, list[dict[str, Any]]]]:
    """Concurrently index `(dir_rel -> folder_id, file_rel -> [remote_file_dicts])` via BFS."""
    norm_root = normalize_code(root_folder_id)
    dirs: dict[str, str] = {"": norm_root}
    files_by_rel: dict[str, list[dict[str, Any]]] = {}
    visited: set[str] = {norm_root}
    lock = threading.Lock()
    guard = NameGuard(client)

    def scan_one_folder(folder_id: str, rel_parts: list[str]) -> list[tuple[str, list[str]]]:
        """Page one folder and return its subfolders; collect its files and directories."""
        seen: set[str] = set()
        subfolders: list[tuple[str, list[str]]] = []
        page = 1
        while True:
            resp = client.info(folder_id, page=page, page_size=1000, password=password, _end=end)
            data = resp["data"]
            if data.get("type") != "folder":
                raise GofileError("INVALID_INPUT", "Sync remote target must be a folder")
            children = data.get("children") or {}
            fresh = 0
            for child in children.values():
                cid = child.get("id")
                if not isinstance(cid, str) or cid in seen:
                    continue
                seen.add(cid)
                fresh += 1
                if not guard.allows(child.get("name")):
                    continue
                name = str(child.get("name"))
                sub_parts = [*rel_parts, name]
                rel = "/".join(sub_parts)
                if child.get("type") == "folder":
                    ncid = normalize_code(cid)
                    with lock:
                        dirs.setdefault(rel, ncid)
                        if ncid not in visited:
                            visited.add(ncid)
                            subfolders.append((ncid, sub_parts))
                elif child.get("type") == "file":
                    with lock:
                        files_by_rel.setdefault(rel, []).append({**child, "_parts": rel_parts})
            meta = resp.get("metadata") or {}
            if (
                meta.get("hasNextPage") is False
                or fresh == 0
                or len(children) < 1000
                or page >= MAX_SYNC_PAGES
            ):
                break
            page += 1
        return subfolders

    frontier: list[tuple[str, list[str]]] = [(norm_root, [])]
    pool_size = max(1, min(index_workers, 32))
    with ThreadPoolExecutor(max_workers=pool_size) as pool:
        while frontier:
            futures: list[Future[list[tuple[str, list[str]]]]] = [
                pool.submit(scan_one_folder, fid, rparts) for fid, rparts in frontier
            ]
            next_frontier: list[tuple[str, list[str]]] = []
            for fut in futures:
                next_frontier.extend(fut.result())
            frontier = next_frontier

    return dirs, files_by_rel
