"""Content-addressed remote deduplication (`gft dedup`).

Single-folder or recursive trees of up to `1,000,000` pages are indexed breadth-first and
concurrently. Files are grouped by `(size, md5)`, or by `(parent_rel, name, size, md5)` when
`same_name=True`. The `oldest` or `newest` copy of each group is kept as canonical; duplicates are
deleted in 500-ID batches.
"""

import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import NameGuard, normalize_code

MAX_DEDUP_PAGES = 1_000_000


def _collect_owned_files(
    client: Any,
    root_folder_id: str,
    *,
    recursive: bool,
    end: float,
    workers: int = 8,
) -> list[dict[str, Any]]:
    norm_root = normalize_code(root_folder_id)
    collected: list[dict[str, Any]] = []
    visited: set[str] = {norm_root}
    lock = threading.Lock()
    guard = NameGuard(client)

    def scan_folder(folder_id: str, rel_parts: list[str]) -> list[tuple[str, list[str]]]:
        """Page one folder, collect its files, and return the subfolders left to scan."""
        seen_ids: set[str] = set()
        subfolders: list[tuple[str, list[str]]] = []
        local_files: list[dict[str, Any]] = []
        page = 1
        while True:
            resp = client.info(folder_id, page=page, page_size=1000, _end=end)
            data = resp.get("data") or {}
            if data.get("type") != "folder":
                raise GofileError("INVALID_INPUT", "Deduplication target must be a folder")
            children = data.get("children") or {}
            values = children.values() if isinstance(children, dict) else children
            fresh = 0
            for child in values:
                cid = child.get("id")
                if not isinstance(cid, str) or cid in seen_ids:
                    continue
                seen_ids.add(cid)
                fresh += 1
                if not guard.allows(child.get("name")):
                    continue
                name = str(child.get("name"))
                ctype = child.get("type")
                if ctype == "folder" and recursive:
                    ncid = normalize_code(cid)
                    with lock:
                        if ncid not in visited:
                            visited.add(ncid)
                            subfolders.append((ncid, [*rel_parts, name]))
                elif ctype == "file":
                    parent_rel = "/".join(rel_parts)
                    full_rel = f"{parent_rel}/{name}" if parent_rel else name
                    local_files.append(
                        {
                            "id": normalize_code(cid),
                            "name": name,
                            "parent_rel": parent_rel,
                            "path": full_rel,
                            "size": int(child.get("size") or 0),
                            "md5": str(child.get("md5") or "").lower(),
                            "create_time": int(child.get("createTime") or 0),
                        }
                    )
            meta = resp.get("metadata") or {}
            has_next = meta.get("hasNextPage")
            if has_next is False:
                break
            if has_next is True and fresh == 0:
                raise GofileError("SCHEMA_ERROR", "Dedup pagination made no progress")
            if has_next is not True and (fresh == 0 or len(children) < 1000):
                break
            if page >= MAX_DEDUP_PAGES:
                raise GofileError(
                    "SCHEMA_ERROR", "Dedup pagination limit reached before completion"
                )
            page += 1
        with lock:
            collected.extend(local_files)
        return subfolders

    frontier: list[tuple[str, list[str]]] = [(norm_root, [])]
    pool_size = max(1, min(workers, 32))
    with ThreadPoolExecutor(max_workers=pool_size) as pool:
        while frontier:
            futures: list[Future[list[tuple[str, list[str]]]]] = [
                pool.submit(scan_folder, fid, rparts) for fid, rparts in frontier
            ]
            next_frontier: list[tuple[str, list[str]]] = []
            for fut in futures:
                next_frontier.extend(fut.result())
            frontier = next_frontier

    return collected


def dedup_folder(
    client: Any,
    folder_id: str,
    *,
    recursive: bool = True,
    same_name: bool = False,
    keep: str = "oldest",
    workers: int = 8,
    apply: bool = False,
) -> dict[str, Any]:
    """Audit (and optionally prune when `apply=True`) duplicate files in `folder_id`."""
    if keep not in ("oldest", "newest"):
        raise GofileError("INVALID_INPUT", "dedup `keep` strategy must be 'oldest' or 'newest'")
    client.require_owner()
    end = time.monotonic() + float(getattr(client, "deadline", 600))
    files = _collect_owned_files(client, folder_id, recursive=recursive, end=end, workers=workers)

    buckets: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for item in files:
        if not item["md5"]:
            continue
        key: tuple[Any, ...] = (
            (item["parent_rel"], item["name"], item["size"], item["md5"])
            if same_name
            else (item["size"], item["md5"])
        )
        buckets.setdefault(key, []).append(item)

    groups_out: list[dict[str, Any]] = []
    duplicate_ids: list[str] = []
    reclaimable_bytes = 0

    for entries in buckets.values():
        if len(entries) <= 1:
            continue
        if keep == "newest":
            ordered = sorted(entries, key=lambda x: (-x["create_time"], x["path"], x["id"]))
        else:
            ordered = sorted(entries, key=lambda x: (x["create_time"], x["path"], x["id"]))
        kept = ordered[0]
        dups = ordered[1:]
        for d in dups:
            duplicate_ids.append(d["id"])
            reclaimable_bytes += d["size"]
        groups_out.append(
            {
                "md5": kept["md5"],
                "size": kept["size"],
                "kept": {"id": kept["id"], "path": kept["path"]},
                "duplicates": [{"id": d["id"], "path": d["path"]} for d in dups],
            }
        )

    deleted_count = 0
    if apply and duplicate_ids:
        for idx in range(0, len(duplicate_ids), 500):
            batch = duplicate_ids[idx : idx + 500]
            client.delete(batch)
            deleted_count += len(batch)

    return {
        "folder_id": normalize_code(folder_id),
        "recursive": recursive,
        "same_name_only": same_name,
        "keep": keep,
        "applied": apply,
        "scanned_files": len(files),
        "files_without_md5": sum(1 for item in files if not item["md5"]),
        "duplicate_groups": len(groups_out),
        "duplicate_files": len(duplicate_ids),
        "reclaimable_bytes": reclaimable_bytes,
        "deleted_files": deleted_count,
        "groups": groups_out,
    }


def clone_content(
    client: Any,
    source: str,
    destination_folder_id: str,
    *,
    password: Optional[str] = None,
) -> dict[str, Any]:
    """Server-side cloud copy of a public share code/URL or content UUID into `destination_folder_id`."""
    client.require_owner()
    code = normalize_code(source)
    dest = normalize_code(destination_folder_id)
    end = time.monotonic() + float(getattr(client, "deadline", 300))
    info_resp = client.info(code, page=1, page_size=1, password=password, _end=end)
    data = info_resp.get("data") or {}
    resolved_id = data.get("id")
    if not isinstance(resolved_id, str) or not resolved_id.strip():
        raise GofileError("SCHEMA_ERROR", "Unable to resolve content UUID for server-side clone")
    copy_resp = client.manage(
        "copy", normalize_code(resolved_id), destination=dest, password=password
    )
    return {
        "ok": True,
        "source": code,
        "resolved_id": normalize_code(resolved_id),
        "source_type": data.get("type"),
        "source_name": data.get("name"),
        "destination_folder_id": dest,
        "response": copy_resp,
    }
