"""Incremental synchronization (`push`, `pull`, `--mirror`, and `--bidirectional`).

Uses parallel BFS remote tree indexing (`index_workers`), multi-core local hashing,
and optional persistent SQLite WAL `LocalHashCache` (`hash_cache`) so unchanged
multi-terabyte trees synchronize in milliseconds with zero payload disk reads.

A push keeps one remote object per local path: a changed file is uploaded again
and the superseded object is removed afterwards. A pull that meets several remote
objects with one path downloads the newest and reports the older ones.
"""

import hashlib
import os
import threading
import time
import unicodedata
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Optional, Sequence, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import NameGuard, normalize_code, safe_destination
from gofile_tool.filesystem.source import hashes, open_source
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.hash_cache import LocalHashCache
from gofile_tool.transfers.upload_plan import plan_upload

MAX_SYNC_PUSH_WORKERS = 256
MAX_SYNC_PULL_WORKERS = 1024
MAX_SYNC_PAGES = 1_000_000

# Suffixes the download worker reserves next to a destination while it writes.
_SYNC_TEMP_SUFFIXES = ("", ".part", ".part.json", ".part.gftseg")
_DUPLICATE_WARNING_LIMIT = 20


def _fold_path(path: Path) -> str:
    """Fold a destination the way a case-insensitive filesystem compares names."""
    return unicodedata.normalize("NFC", str(path)).casefold()


def _reject_colliding_destinations(out_root: Path, files: Sequence[Mapping[str, Any]]) -> None:
    """Fail before any download when two remote files cannot share one local tree.

    Several entries with exactly the same path are fine; they are resolved by
    :func:`_resolve_duplicate_destinations`. Names that differ only by case, an
    entry that is a file where another needs a directory, and a file whose name
    equals the temporary name another download reserves stay ambiguous, so they
    fail here instead of letting one worker win the destination lock and
    reporting the other as a transient ``BUSY`` partial failure.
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

    Gofile allows several objects with one name in a folder, so a pull has to
    choose: the newest ``createTime`` wins (ties go to the last listing entry)
    and every skipped duplicate is reported through the client's warning sink.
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
            results = list(pool.map(_one, files))
    else:
        results = [_one(item) for item in files]
    return {rel: dig for rel, dig in results if dig is not None}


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
    """Push new/changed files from `source_dir` into owned Gofile `folder_id`.

    A changed file is uploaded again and the superseded remote object is removed
    once every upload succeeded, so each local path maps to exactly one remote
    object. Remote files without a local counterpart are kept unless `mirror`.
    A file that vanishes between planning and hashing is skipped and listed in
    `vanished`; with `mirror` its remote object is kept until the next run.
    """
    client.require_owner()
    if (
        not isinstance(workers, int)
        or isinstance(workers, bool)
        or not 1 <= workers <= MAX_SYNC_PUSH_WORKERS
    ):
        raise GofileError("INVALID_INPUT", f"workers must be 1..{MAX_SYNC_PUSH_WORKERS}")
    root = Path(source_dir).resolve()
    if not root.is_dir():
        raise GofileError("INVALID_INPUT", "Sync push source must be an existing directory")
    end = time.monotonic() + client.deadline
    plan = plan_upload(root, recursive=True, **selection)
    remote_dirs, remote_files = _index_remote_tree(
        client, folder_id, end, index_workers=min(max(workers, 1), 32)
    )

    cache_stats: Optional[dict[str, int]] = None
    if hash_cache is not None:
        cache = LocalHashCache(hash_cache)
        local_digests, cache_stats = cache.hash_tree(
            root, plan["files"], end, client.remaining, force_checksum=checksum
        )
    else:
        local_digests = _parallel_local_hashes(root, plan["files"], end, client, workers)

    # A file that vanished between planning and hashing is neither uploaded nor treated as
    # a mirror orphan: its remote object is left for the next run, when the plan no longer
    # contains it.
    live_files = [item for item in plan["files"] if item["path"] in local_digests]
    vanished = [item["path"] for item in plan["files"] if item["path"] not in local_digests]

    local_rel_set = {item["path"] for item in plan["files"]}
    local_dir_set = set(plan["directories"])

    to_upload: list[dict[str, Any]] = []
    stale_remote_ids: list[str] = []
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

    orphan_file_rels: list[str] = []
    orphan_dir_rels: list[str] = []
    if mirror:
        for rel, rlist in sorted(remote_files.items()):
            if rel not in local_rel_set:
                orphan_file_rels.append(rel)
                for r in rlist:
                    stale_remote_ids.append(normalize_code(r["id"]))
        for drel in sorted(remote_dirs, key=lambda s: s.count("/"), reverse=True):
            if drel and drel not in local_dir_set:
                orphan_dir_rels.append(drel)
                stale_remote_ids.append(remote_dirs[drel])

    missing_dirs = [d for d in plan["directories"] if d not in remote_dirs]
    if dry_run:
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
        controller = transfer_window(client, min(workers, len(to_upload)))
        with ThreadPoolExecutor(max_workers=min(workers, len(to_upload))) as pool:
            list(pool.map(_push_one, to_upload))
    if errors:
        raise errors[0]

    uploaded_by_rel = {entry["file"]: entry["file_id"] for entry in uploaded}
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
    warning_sink = getattr(client, "warnings", None)
    if isinstance(warning_sink, list):
        warning_sink.extend(replace_warnings)

    deleted_count = replaced
    if mirror and stale_remote_ids:
        unique_ids = list(dict.fromkeys(stale_remote_ids))
        for batch_idx in range(0, len(unique_ids), 500):
            chunk_ids = unique_ids[batch_idx : batch_idx + 500]
            client.delete(chunk_ids)
            deleted_count += len(chunk_ids)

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


def sync_pull(
    client: Any,
    remote_code: str,
    local_dir: Union[str, os.PathLike[str]],
    *,
    workers: int = 4,
    segments: int = 1,
    password: Optional[str] = None,
    dry_run: bool = False,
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
    **selection: Any,
) -> dict[str, Any]:
    """Two-way merge between `local_dir` and owned Gofile `folder_id`.

    Files missing on either side are copied. A file that changed locally replaces
    its remote counterpart; remote-only files are never deleted.
    """
    client.require_owner()
    root = Path(local_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    push_workers = min(workers, MAX_SYNC_PUSH_WORKERS)
    pull_res = sync_pull(
        client,
        folder_id,
        root,
        workers=workers,
        segments=segments,
        password=password,
        dry_run=dry_run,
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
