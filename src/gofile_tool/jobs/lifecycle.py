"""Cold-expiry lifecycle auditing, proactive expiry extension, and self-healing (`gft lifecycle`)."""

import os
import time
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import NameGuard, normalize_code
from gofile_tool.transfers.sync import _index_remote_tree, sync_push
from gofile_tool.transfers.upload_plan import plan_upload


def _scan_lifecycle_nodes(client: Any, root_folder_id: str, end: float) -> list[dict[str, Any]]:
    norm_root = normalize_code(root_folder_id)
    visited: set[str] = set()
    items: list[dict[str, Any]] = []
    guard = NameGuard(client)

    def walk(fid: str, rel_parts: list[str]) -> None:
        """Record one folder and its files, then recurse into its subfolders."""
        if fid in visited:
            return
        visited.add(fid)
        data = client.info(fid, page=1, page_size=1000, _end=end)["data"]
        if data.get("type") != "folder":
            raise GofileError("INVALID_INPUT", "Lifecycle target must be a folder")
        exp = data.get("expiry")
        items.append(
            {
                "id": normalize_code(str(data.get("id") or fid)),
                "type": "folder",
                "path": "/".join(rel_parts) or "/",
                "expiry": int(exp) if isinstance(exp, (int, float)) and exp > 0 else None,
                "frozen": False,
                "size": 0,
            }
        )
        children = data.get("children") or {}
        vals = children.values() if isinstance(children, dict) else children
        for ch in vals:
            cid = ch.get("id")
            if not isinstance(cid, str):
                continue
            ncid = normalize_code(cid)
            if not guard.allows(ch.get("name")):
                continue
            nm = str(ch.get("name"))
            sub = [*rel_parts, nm]
            if ch.get("type") == "folder":
                walk(ncid, sub)
            elif ch.get("type") == "file":
                cexp = ch.get("expiry")
                items.append(
                    {
                        "id": ncid,
                        "type": "file",
                        "path": "/".join(sub),
                        "expiry": int(cexp)
                        if isinstance(cexp, (int, float)) and cexp > 0
                        else None,
                        "frozen": bool(ch.get("isFrozen")),
                        "size": int(ch.get("size") or 0),
                    }
                )

    walk(norm_root, [])
    return items


def lifecycle_audit(
    client: Any,
    folder_id: str,
    *,
    warn_within_seconds: int = 7 * 86400,
    local_mirror: Optional[Union[str, os.PathLike[str]]] = None,
) -> dict[str, Any]:
    """Audit remote tree health: expiring items, cold-frozen files, and missing mirror files."""
    if type(warn_within_seconds) is not int or warn_within_seconds < 0:
        raise GofileError("INVALID_INPUT", "warn_within_seconds must be a non-negative integer")
    client.require_owner()
    now_ts = int(time.time())
    end = time.monotonic() + float(getattr(client, "deadline", 600))
    nodes = _scan_lifecycle_nodes(client, folder_id, end)

    expiring_soon = [
        n for n in nodes if n["expiry"] is not None and n["expiry"] <= now_ts + warn_within_seconds
    ]
    frozen_files = [n for n in nodes if n["frozen"]]

    missing_from_remote: list[str] = []
    if local_mirror is not None:
        mroot = Path(local_mirror).resolve()
        if not mroot.is_dir():
            raise GofileError("INVALID_INPUT", "local_mirror must be an existing directory")
        plan = plan_upload(mroot, recursive=True)
        _, remote_files = _index_remote_tree(client, folder_id, end)
        for fitem in plan["files"]:
            rel = str(fitem["path"])
            if rel not in remote_files:
                missing_from_remote.append(rel)

    healthy = not expiring_soon and not frozen_files and not missing_from_remote
    return {
        "ok": True,
        "folder_id": normalize_code(folder_id),
        "healthy": healthy,
        "scanned_items": len(nodes),
        "expiring_soon": expiring_soon,
        "frozen_files": frozen_files,
        "missing_from_remote": missing_from_remote,
    }


def lifecycle_keepalive(
    client: Any,
    folder_id: str,
    *,
    extend_seconds: int = 30 * 86400,
    only_expiring_within: Optional[int] = None,
) -> dict[str, Any]:
    """Extend `expiry` timestamps across owned folders/items inside `folder_id`."""
    if type(extend_seconds) is not int or extend_seconds < 60:
        raise GofileError("INVALID_INPUT", "extend_seconds must be at least 60 seconds")
    client.require_owner()
    now_ts = int(time.time())
    target_expiry = now_ts + extend_seconds
    end = time.monotonic() + float(getattr(client, "deadline", 600))
    nodes = _scan_lifecycle_nodes(client, folder_id, end)

    updated_ids: list[str] = []
    for n in nodes:
        if n["type"] != "folder":
            continue
        if only_expiring_within is not None:
            exp = n["expiry"]
            if exp is None or exp > now_ts + only_expiring_within:
                continue
        client.manage("set", n["id"], attribute="expiry", value=target_expiry)
        updated_ids.append(n["id"])

    return {
        "ok": True,
        "folder_id": normalize_code(folder_id),
        "new_expiry": target_expiry,
        "updated_count": len(updated_ids),
        "updated_ids": updated_ids,
    }


def lifecycle_heal(
    client: Any,
    local_mirror: Union[str, os.PathLike[str]],
    folder_id: str,
    *,
    workers: int = 4,
    hash_cache: Optional[Union[str, os.PathLike[str]]] = None,
) -> dict[str, Any]:
    """Self-heal missing or altered remote files in `folder_id` from `local_mirror`."""
    res = sync_push(
        client,
        local_mirror,
        folder_id,
        workers=workers,
        dry_run=False,
        mirror=False,
        hash_cache=hash_cache,
    )
    return {
        "ok": True,
        "folder_id": normalize_code(folder_id),
        "healed_files": res["uploaded"],
        "created_folders": res["created_folders"],
        "intact_skipped": res["skipped"],
        "files": res["files"],
    }
