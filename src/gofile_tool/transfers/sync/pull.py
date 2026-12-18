"""Incremental pull and bidirectional synchronisation."""

import hashlib
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import safe_destination
from gofile_tool.filesystem.source import open_source

from .common import MAX_SYNC_PUSH_WORKERS
from .push import sync_push
from .tree import _reject_colliding_destinations, _resolve_duplicate_destinations

MAX_SYNC_PULL_WORKERS = 1024


def sync_pull(
    client: Any,
    remote_code: str,
    local_dir: Union[str, os.PathLike[str]],
    *,
    workers: int = 4,
    segments: int = 1,
    password: Optional[str] = None,
    dry_run: bool = False,
    policy: Optional[str] = None,
    budget: Optional[int] = None,
) -> dict[str, Any]:
    """Pull missing remote files from `remote_code` into `local_dir`.

    When the remote folder holds several objects with one path, the newest is
    downloaded and the older ones are reported as warnings.
    """
    if (
        not isinstance(workers, int)
        or isinstance(workers, bool)
        or not 1 <= workers <= MAX_SYNC_PULL_WORKERS
    ):
        raise GofileError("INVALID_INPUT", f"workers must be 1..{MAX_SYNC_PULL_WORKERS}")
    out_root = Path(local_dir).resolve()
    end = time.monotonic() + client.deadline
    remote_items = client.walk(remote_code, password=password, _end=end)
    _reject_colliding_destinations(out_root, remote_items)
    remote_items, duplicates_skipped = _resolve_duplicate_destinations(
        out_root, remote_items, client
    )

    to_fetch: list[dict[str, Any]] = []
    skipped: list[str] = []
    for f in remote_items:
        dst = safe_destination(out_root, f)
        rel = str(PurePosixPath(*f.get("_parts", []), f["name"]))
        if dst.is_file() and not dst.is_symlink():
            st = dst.stat()
            if st.st_size == f.get("size"):
                md5 = hashlib.md5(usedforsecurity=False)
                with open_source(dst) as fh:
                    for buf in iter(lambda: fh.read(1 << 20), b""):
                        md5.update(buf)
                if md5.hexdigest().lower() == (f.get("md5") or "").lower():
                    skipped.append(rel)
                    continue
            raise GofileError(
                "COLLISION", f"Local file differs from remote during sync pull: {dst}"
            )
        to_fetch.append(f)

    if dry_run:
        return {
            "direction": "pull",
            "dry_run": True,
            "to_download": len(to_fetch),
            "skipped": len(skipped),
            "duplicates_skipped": duplicates_skipped,
            "planned_downloads": [
                str(PurePosixPath(*f.get("_parts", []), f["name"])) for f in to_fetch
            ],
        }

    out_root.mkdir(parents=True, exist_ok=True)
    if to_fetch:
        # `_get_one` bypasses the `Gofile.download` path, so the download cap
        # must be enforced here against the exact bytes this pull will fetch.
        # `budget` is the per-run allowance left after the push side (a
        # bidirectional run must not pass each direction separately).
        from gofile_tool.policy import assert_bytes_planned

        assert_bytes_planned(
            sum(int(f.get("size") or 0) for f in to_fetch),
            policy,
            cap=budget,
        )
    results: list[dict[str, Any]] = []
    if to_fetch:
        with ThreadPoolExecutor(max_workers=min(workers, len(to_fetch))) as pool:
            results = list(
                pool.map(
                    lambda f: client._get_one(f, out_root, True, segments=segments, _end=end),
                    to_fetch,
                )
            )
    failed = sum(not r.get("ok") for r in results)
    if failed:
        raise GofileError("PARTIAL_FAILURE", f"{failed} files failed during sync pull")
    return {
        "direction": "pull",
        "dry_run": False,
        "downloaded": len(results),
        "skipped": len(skipped),
        "duplicates_skipped": duplicates_skipped,
        "files": results,
    }


def sync_bidirectional(
    client: Any,
    local_dir: Union[str, os.PathLike[str]],
    folder_id: str,
    *,
    workers: int = 4,
    segments: int = 1,
    password: Optional[str] = None,
    dry_run: bool = False,
    hash_cache: Optional[Union[str, os.PathLike[str]]] = None,
    checksum: bool = False,
    policy: Optional[str] = None,
    **selection: Any,
) -> dict[str, Any]:
    """Two-way merge between `local_dir` and owned Gofile `folder_id`.

    Files missing on either side are copied. A file that changed locally replaces
    its remote counterpart; remote-only files are never deleted.
    """
    client.require_owner()
    root = Path(local_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    pull_budget: Optional[int] = None
    if not dry_run:
        from gofile_tool.policy import planned_bytes_cap

        cap = planned_bytes_cap(policy)
        if cap is not None:
            # Both directions share one per-run allowance: reserve the push
            # side's bytes first and let the pull check what remains.
            from gofile_tool.transfers.upload_plan import plan_upload

            push_bytes = int(plan_upload(root, recursive=True, **selection).get("total_bytes") or 0)
            pull_budget = cap - push_bytes
    push_workers = min(workers, MAX_SYNC_PUSH_WORKERS)
    pull_res = sync_pull(
        client,
        folder_id,
        root,
        workers=workers,
        segments=segments,
        password=password,
        dry_run=dry_run,
        policy=policy,
        budget=pull_budget,
    )
    push_res = sync_push(
        client,
        root,
        folder_id,
        workers=push_workers,
        dry_run=dry_run,
        mirror=False,
        hash_cache=hash_cache,
        checksum=checksum,
        **selection,
    )
    return {
        "direction": "bidirectional",
        "dry_run": dry_run,
        "pull": pull_res,
        "push": push_res,
        "downloaded": pull_res.get("to_download" if dry_run else "downloaded", 0),
        "uploaded": push_res.get("to_upload" if dry_run else "uploaded", 0),
    }
