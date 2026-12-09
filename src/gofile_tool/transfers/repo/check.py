"""Repository consistency check and pruning."""

import time
from typing import Any, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code

from .common import CHUNK_SUFFIX, SNAPSHOT_SUFFIX, _open_or_verify_repo
from .objects import _list_folder_all, _read_remote_bytes
from .snapshots import _decode_snapshot_doc, _require_passphrase_for_encrypted


def repo_check(
    client: Any,
    folder_id: str,
    *,
    prune: bool = False,
    passphrase: Optional[str] = None,
) -> dict[str, Any]:
    """Audit repository referential integrity and optionally prune unreferenced chunks.

    An encrypted repository requires its passphrase: the audit reads snapshot
    metadata, which is never exposed without the key.
    """
    client.require_owner()
    end = time.monotonic() + float(getattr(client, "deadline", 1200))
    cfg, obj_folder_id, snap_folder_id, _ = _open_or_verify_repo(
        client, normalize_code(folder_id), end
    )
    _require_passphrase_for_encrypted(cfg, passphrase)
    _, snap_files = _list_folder_all(client, snap_folder_id, end)
    _, obj_files = _list_folder_all(client, obj_folder_id, end)

    referenced: set[str] = set()
    snapshot_count = 0
    for nm, meta in sorted(snap_files.items()):
        if not nm.endswith(SNAPSHOT_SUFFIX):
            continue
        snapshot_count += 1
        doc = _decode_snapshot_doc(_read_remote_bytes(client, meta, end), passphrase)
        for fentry in doc.get("files", []):
            for cref in fentry.get("chunks", []):
                referenced.add(str(cref["sha256"]))

    stored: dict[str, str] = {
        nm[: -len(CHUNK_SUFFIX)]: str(meta["id"])
        for nm, meta in obj_files.items()
        if nm.endswith(CHUNK_SUFFIX)
    }
    missing = sorted(referenced - set(stored))
    orphans = sorted(set(stored) - referenced)
    pruned = 0
    if prune and orphans:
        orphan_ids = [stored[h] for h in orphans]
        for i in range(0, len(orphan_ids), 500):
            client.delete(orphan_ids[i : i + 500])
        pruned = len(orphan_ids)

    if missing:
        raise GofileError("INTEGRITY_ERROR", f"Repository missing {len(missing)} referenced chunks")
    return {
        "ok": True,
        "snapshots_checked": snapshot_count,
        "referenced_chunks": len(referenced),
        "stored_chunks": len(stored),
        "orphan_chunks": len(orphans),
        "pruned_chunks": pruned,
    }
