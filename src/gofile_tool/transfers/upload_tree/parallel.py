"""Parallel (`workers>1`) directory upload executor: level-by-level mkdir, then a file pool."""

import threading
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any, cast

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.transfers.aimd import gated, transfer_window

from .common import _JobRun
from .ledger import _checkpoint, _create_folder_remote


def run_parallel(run: _JobRun) -> None:
    """Create folders breadth-first per level, then upload files concurrently.

    Every in-flight mutation is tracked in `state["inflight"]` under the pool lock, so an
    interrupted job never replays an uncertain remote write.
    """
    client, root, end, plan, state = run.client, run.root, run.end, run.plan, run.state
    journal = run.journal
    lock = threading.Lock()
    active: dict[str, dict[str, str]] = {}

    def _sync_inflight() -> None:
        state["inflight"] = list(active.values()) if active else None

    by_depth: dict[int, list[str]] = {}
    for directory in plan["directories"]:
        if directory not in state["directories"]:
            by_depth.setdefault(directory.count("/"), []).append(directory)

    for depth in sorted(by_depth):
        level_dirs = by_depth[depth]

        def _mkdir_task(d: str) -> None:
            parent, _, name = d.rpartition("/")
            with lock:
                active[f"mkdir:{d}"] = {"kind": "mkdir", "path": d}
                _sync_inflight()
                _checkpoint(journal, state)
                parent_id = state["directories"][parent]
            folder_id = _create_folder_remote(client, parent_id, name, end)
            with lock:
                state["directories"][d] = folder_id
                active.pop(f"mkdir:{d}", None)
                _sync_inflight()
                _checkpoint(journal, state, dir_done=(d, folder_id))

        with ThreadPoolExecutor(max_workers=min(run.workers, len(level_dirs))) as pool:
            list(pool.map(_mkdir_task, level_dirs))

    ordered_results: dict[str, dict[str, Any]] = {}
    pending_items = []
    for item in plan["files"]:
        p = item["path"]
        rec = state["files"][p]
        if rec["state"] == "done":
            ordered_results[p] = {"file": p, "ok": True, "skipped": True, "file_id": rec["id"]}
            if run.on_event:
                run.on_event(
                    {
                        "event": "file_done",
                        "file": p,
                        "ok": True,
                        "skipped": True,
                        "file_id": rec["id"],
                    }
                )
        else:
            pending_items.append(item)

    first_error: list[BaseException] = []

    def _upload_task(item: Mapping[str, Any]) -> None:
        p = str(item["path"])
        parent = p.rpartition("/")[0]
        try:
            record = state["files"][p]
            with lock:
                if first_error:
                    return
                active[f"upload:{p}"] = {"kind": "upload", "path": p}
                _sync_inflight()
                _checkpoint(journal, state)
                folder_id = normalize_code(state["directories"][parent])
            res = gated(
                controller,
                client.upload,
                root / p,
                folder_id=folder_id,
                _end=end,
                expected=cast(dict[str, int], dict(item["source_identity"], size=item["size"])),
            )
            if not res.get("verified_remote") or res.get("sha256") != record["sha256"]:
                raise GofileError(
                    "INTEGRITY_ERROR",
                    "Remote upload not verified; reconciliation required",
                )
            fid = normalize_code(res["file_id"])
            with lock:
                record.update(state="done", id=fid)
                active.pop(f"upload:{p}", None)
                _sync_inflight()
                _checkpoint(journal, state, file_done=(p, fid))
                ordered_results[p] = dict(res, file=p)
                if run.on_event:
                    run.on_event(
                        {
                            "event": "file_done",
                            "file": p,
                            "ok": True,
                            "skipped": False,
                            "file_id": fid,
                            "size": res.get("size"),
                            "sha256": res.get("sha256"),
                        }
                    )
        except BaseException as exc:
            with lock:
                if not first_error:
                    first_error.append(exc)

    if pending_items:
        controller = transfer_window(client, min(run.workers, len(pending_items)), fresh=True)
        with ThreadPoolExecutor(max_workers=min(run.workers, len(pending_items))) as pool:
            list(pool.map(_upload_task, pending_items))
    for item in plan["files"]:
        if item["path"] in ordered_results:
            run.results.append(ordered_results[item["path"]])
    if first_error:
        raise first_error[0]
