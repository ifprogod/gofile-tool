"""Incremental push of new and changed local files."""

import os
import threading
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.filesystem.source import hashes, open_source
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.hash_cache import LocalHashCache
from gofile_tool.transfers.pool import windowed_map
from gofile_tool.transfers.upload_plan import UploadPlan, _PlannedFile, plan_upload

from .common import MAX_SYNC_PUSH_WORKERS
from .tree import _index_remote_tree


def _parallel_local_hashes(
    root: Path, files: Sequence[Mapping[str, Any]], end: float, client: Any, workers: int
) -> dict[str, dict[str, str]]:
    def _one(item: Mapping[str, Any]) -> tuple[str, Optional[dict[str, str]]]:
        rel = str(item["path"])
        full = root / rel
        try:
            with open_source(full) as fh:
                return rel, hashes(fh, end, client.remaining)
        except GofileError as exc:
            # A file that vanished after planning is skipped; anything else still fails.
            if exc.code != "UNSAFE_PATH" or os.path.lexists(full):
                raise
            return rel, None

    if workers > 1 and len(files) > 1:
        hw = min(workers, os.cpu_count() or 4, 32, len(files))
        with ThreadPoolExecutor(max_workers=hw) as pool:
            results = list(windowed_map(pool, _one, files, hw))
    else:
        results = [_one(item) for item in files]
    return {rel: dig for rel, dig in results if dig is not None}


def _validate_sync_push(workers: Any, source_dir: Union[str, os.PathLike[str]]) -> Path:
    """Validate push bounds and return the resolved source root."""
    if (
        not isinstance(workers, int)
        or isinstance(workers, bool)
        or not 1 <= workers <= MAX_SYNC_PUSH_WORKERS
    ):
        raise GofileError("INVALID_INPUT", f"workers must be 1..{MAX_SYNC_PUSH_WORKERS}")
    root = Path(source_dir).resolve()
    if not root.is_dir():
        raise GofileError("INVALID_INPUT", "Sync push source must be an existing directory")
    return root


def _compute_local_digests(
    root: Path,
    plan: UploadPlan,
    end: float,
    client: Any,
    workers: int,
    hash_cache: Optional[Union[str, os.PathLike[str]]],
    checksum: bool,
) -> tuple[dict[str, Any], Optional[dict[str, int]]]:
    """Hash every planned file locally, optionally through the persistent hash cache."""
    if hash_cache is not None:
        cache = LocalHashCache(hash_cache)
        try:
            local_digests, cache_stats = cache.hash_tree(
                root,
                plan["files"],
                end,
                client.remaining,
                force_checksum=checksum,
                workers=workers,
            )
        finally:
            cache.close()
        return local_digests, cache_stats
    return _parallel_local_hashes(root, plan["files"], end, client, workers), None


def _split_live_missing(
    plan: UploadPlan,
    local_digests: dict[str, Any],
    remote_dirs: dict[str, str],
) -> tuple[list[_PlannedFile], list[str], list[str]]:
    """Partition the plan into live files, vanished paths, and directories still to create."""
    live_files = [item for item in plan["files"] if item["path"] in local_digests]
    vanished = [item["path"] for item in plan["files"] if item["path"] not in local_digests]
    missing_dirs = [d for d in plan["directories"] if d not in remote_dirs]
    return live_files, vanished, missing_dirs


def _classify_push_plan(
    live_files: list[_PlannedFile],
    local_digests: dict[str, Any],
    remote_files: dict[str, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[str], dict[str, list[str]]]:
    """Split live files into uploads, skips, and superseded remote ids by digest match."""
    to_upload: list[dict[str, Any]] = []
    superseded: dict[str, list[str]] = {}
    skipped: list[str] = []
    for item in live_files:
        rel = item["path"]
        digest = local_digests[rel]
        existing = remote_files.get(rel, [])
        matched = [
            r
            for r in existing
            if r.get("size") == item["size"]
            and (r.get("md5") or "").lower() == digest["md5"].lower()
        ]
        if matched:
            skipped.append(rel)
            keep_id = matched[0].get("id")
            stale = [
                r["id"] for r in existing if isinstance(r.get("id"), str) and r["id"] != keep_id
            ]
        else:
            to_upload.append({**item, "md5": digest["md5"], "sha256": digest["sha256"]})
            stale = [r["id"] for r in existing if isinstance(r.get("id"), str)]
        if stale:
            superseded[rel] = stale
    return to_upload, skipped, superseded


def _collect_mirror_orphans(
    remote_files: dict[str, list[dict[str, Any]]],
    remote_dirs: dict[str, str],
    local_rel_set: set[str],
    local_dir_set: set[str],
) -> tuple[list[str], list[str], list[str]]:
    """Collect remote files and folders with no local counterpart (mirror mode)."""
    orphan_file_rels: list[str] = []
    orphan_dir_rels: list[str] = []
    stale_remote_ids: list[str] = []
    for rel, rlist in sorted(remote_files.items()):
        if rel not in local_rel_set:
            orphan_file_rels.append(rel)
            stale_remote_ids.extend(normalize_code(r["id"]) for r in rlist)
    for drel in sorted(remote_dirs, key=lambda s: s.count("/"), reverse=True):
        if drel and drel not in local_dir_set:
            orphan_dir_rels.append(drel)
            stale_remote_ids.append(remote_dirs[drel])
    return orphan_file_rels, orphan_dir_rels, stale_remote_ids


def _push_dry_run_report(
    to_upload: list[dict[str, Any]],
    missing_dirs: list[str],
    skipped: list[str],
    superseded: dict[str, list[str]],
    stale_remote_ids: list[str],
    orphan_file_rels: list[str],
    orphan_dir_rels: list[str],
    vanished: list[str],
    cache_stats: Optional[dict[str, int]],
    mirror: bool,
) -> dict[str, Any]:
    """Build the dry-run projection without performing any remote mutation."""
    out: dict[str, Any] = {
        "direction": "push",
        "dry_run": True,
        "mirror": mirror,
        "planned_uploads": [u["path"] for u in to_upload],
        "planned_mkdirs": missing_dirs,
        "skipped": len(skipped),
        "to_upload": len(to_upload),
    }
    if cache_stats is not None:
        out["hash_cache"] = cache_stats
    if vanished:
        out["vanished"] = vanished
    out["planned_replacements"] = sum(len(ids) for ids in superseded.values())
    if mirror:
        out["planned_remote_deletes"] = len(stale_remote_ids) + out["planned_replacements"]
        out["orphan_files"] = orphan_file_rels
        out["orphan_folders"] = orphan_dir_rels
    return out


def _delete_superseded_batches(
    client: Any,
    superseded: dict[str, list[str]],
    uploaded_by_rel: dict[str, str],
) -> tuple[int, list[str]]:
    """Delete superseded remote ids (minus fresh uploads) in batches; warn after a failure."""
    replace_ids = list(
        dict.fromkeys(
            normalize_code(rid)
            for rel, ids in superseded.items()
            for rid in ids
            if rid != uploaded_by_rel.get(rel)
        )
    )
    replaced = 0
    replace_warnings: list[str] = []
    for batch_idx in range(0, len(replace_ids), 500):
        chunk_ids = replace_ids[batch_idx : batch_idx + 500]
        try:
            client.delete(chunk_ids)
        except GofileError as exc:
            # The new objects are already stored; a failed cleanup only leaves
            # the superseded copies behind and the next push retries.
            replace_warnings.append(
                f"Could not remove {len(chunk_ids)} superseded remote copies: {exc}"
            )
            continue
        replaced += len(chunk_ids)
    return replaced, replace_warnings


def _delete_remote_id_batches(client: Any, remote_ids: list[str]) -> int:
    """Delete unique remote ids in batches; return the deleted count."""
    unique_ids = list(dict.fromkeys(remote_ids))
    deleted = 0
    for batch_idx in range(0, len(unique_ids), 500):
        chunk_ids = unique_ids[batch_idx : batch_idx + 500]
        client.delete(chunk_ids)
        deleted += len(chunk_ids)
    return deleted


def _push_result(
    client: Any,
    mirror: bool,
    missing_dirs: list[str],
    uploaded: list[dict[str, Any]],
    skipped: list[str],
    replaced: int,
    replace_warnings: list[str],
    cache_stats: Optional[dict[str, int]],
    vanished: list[str],
    deleted_count: int,
) -> dict[str, Any]:
    """Assemble the push result envelope and forward replace warnings to the client."""
    warning_sink = getattr(client, "warnings", None)
    if isinstance(warning_sink, list):
        warning_sink.extend(replace_warnings)
    result: dict[str, Any] = {
        "direction": "push",
        "dry_run": False,
        "mirror": mirror,
        "created_folders": len(missing_dirs),
        "uploaded": len(uploaded),
        "skipped": len(skipped),
        "replaced": replaced,
        "files": uploaded,
    }
    if replace_warnings:
        result["replace_warnings"] = replace_warnings
    if cache_stats is not None:
        result["hash_cache"] = cache_stats
    if vanished:
        result["vanished"] = vanished
    if mirror:
        result["deleted_remote"] = deleted_count
    return result


def sync_push(
    client: Any,
    source_dir: Union[str, os.PathLike[str]],
    folder_id: str,
    *,
    workers: int = 4,
    dry_run: bool = False,
    mirror: bool = False,
    hash_cache: Optional[Union[str, os.PathLike[str]]] = None,
    checksum: bool = False,
    **selection: Any,
) -> dict[str, Any]:
    """Push new and changed files from `source_dir` into owned Gofile `folder_id`.

    A changed file is uploaded again and the superseded remote object is removed once every upload
    succeeded, so each local path maps to exactly one remote object. Remote files without a local
    counterpart are kept unless `mirror`. A file that vanishes between planning and hashing is
    skipped and listed in `vanished`; with `mirror` its remote object is kept until the next run.
    """
    client.require_owner()
    root = _validate_sync_push(workers, source_dir)
    end = time.monotonic() + client.deadline
    plan = plan_upload(root, recursive=True, **selection)
    remote_dirs, remote_files = _index_remote_tree(
        client, folder_id, end, index_workers=min(max(workers, 1), 32)
    )

    local_digests, cache_stats = _compute_local_digests(
        root, plan, end, client, workers, hash_cache, checksum
    )

    # A file that vanished between planning and hashing is neither uploaded nor treated as
    # a mirror orphan: its remote object is left for the next run, when the plan no longer
    # contains it.
    live_files, vanished, missing_dirs = _split_live_missing(plan, local_digests, remote_dirs)

    local_rel_set = {item["path"] for item in plan["files"]}
    local_dir_set = set(plan["directories"])

    to_upload, skipped, superseded = _classify_push_plan(live_files, local_digests, remote_files)

    stale_remote_ids: list[str] = []
    orphan_file_rels: list[str] = []
    orphan_dir_rels: list[str] = []
    if mirror:
        orphan_file_rels, orphan_dir_rels, stale_remote_ids = _collect_mirror_orphans(
            remote_files, remote_dirs, local_rel_set, local_dir_set
        )

    if dry_run:
        return _push_dry_run_report(
            to_upload,
            missing_dirs,
            skipped,
            superseded,
            stale_remote_ids,
            orphan_file_rels,
            orphan_dir_rels,
            vanished,
            cache_stats,
            mirror,
        )

    for d in missing_dirs:
        parent, _, name = d.rpartition("/")
        resp = client.request(
            "POST",
            "/contents/createFolder",
            end=end,
            json={"parentFolderId": remote_dirs[parent], "folderName": name, "public": False},
        )
        remote_dirs[d] = normalize_code(resp["data"]["id"])

    uploaded: list[dict[str, Any]] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def _push_one(item: dict[str, Any]) -> None:
        if errors:
            return
        rel = item["path"]
        parent = rel.rpartition("/")[0]
        try:
            res = gated(
                controller, client.upload, root / rel, folder_id=remote_dirs[parent], _end=end
            )
            with lock:
                uploaded.append({"file": rel, "file_id": res["file_id"], "size": item["size"]})
        except BaseException as exc:
            with lock:
                if not errors:
                    errors.append(exc)

    if to_upload:
        controller = transfer_window(client, min(workers, len(to_upload)), fresh=True)
        with ThreadPoolExecutor(max_workers=min(workers, len(to_upload))) as pool:
            list(pool.map(_push_one, to_upload))
    if errors:
        raise errors[0]

    uploaded_by_rel = {entry["file"]: entry["file_id"] for entry in uploaded}
    replaced, replace_warnings = _delete_superseded_batches(client, superseded, uploaded_by_rel)

    deleted_count = replaced
    if mirror and stale_remote_ids:
        deleted_count += _delete_remote_id_batches(client, stale_remote_ids)

    return _push_result(
        client,
        mirror,
        missing_dirs,
        uploaded,
        skipped,
        replaced,
        replace_warnings,
        cache_stats,
        vanished,
        deleted_count,
    )
