"""Debounced cross-platform filesystem watcher triggering incremental `sync_push` (`gft watch`)."""

import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional, Union

from gofile_tool.errors import GofileError, error_summary
from gofile_tool.transfers.sync import sync_push
from gofile_tool.transfers.upload_plan import plan_upload

_Signature = tuple[tuple[str, ...], dict[str, tuple[int, int]]]


def _tree_stat_signature(root: Path, **selection: Any) -> _Signature:
    """Return `(directory names, {rel_path: (size, mtime_ns)})` for the selected tree.

    Directories are part of the signature because `sync_push` creates the ones that are
    missing remotely, so an added or removed empty directory is a change worth a sync.
    """
    plan = plan_upload(root, recursive=True, **selection)
    sig: dict[str, tuple[int, int]] = {}
    for item in plan["files"]:
        rel = str(item["path"])
        st = (root / rel).stat()
        sig[rel] = (st.st_size, st.st_mtime_ns)
    return tuple(sorted(str(name) for name in (plan.get("directories") or ()))), sig


def watch_directory(
    client: Any,
    source_dir: Union[str, os.PathLike[str]],
    folder_id: str,
    *,
    interval: float = 2.0,
    max_cycles: int = 0,
    workers: int = 4,
    hash_cache: Optional[Union[str, os.PathLike[str]]] = None,
    on_sync: Optional[Callable[[dict[str, Any]], None]] = None,
    on_error: Optional[Callable[[Exception], None]] = None,
    stop_event: Optional[threading.Event] = None,
    **selection: Any,
) -> dict[str, Any]:
    """Poll `source_dir` and run incremental `sync_push` only when file stats change.

    Set `max_cycles >= 1` for bounded automation/CI runs, or `max_cycles = 0` for continuous mode.

    Continuous mode survives a failed cycle (a transient network error, or a file that
    vanished while it was being inspected): the error is reported through `on_error`,
    counted in the result, and the next cycle retries because the last successful
    signature is kept. Bounded runs keep failing fast so callers still see the error.
    `last_error` is a bounded, URL-scrubbed summary; `on_error` receives the exception itself.
    """
    if interval <= 0:
        raise GofileError("INVALID_INPUT", "Watch poll interval must be positive")
    if type(max_cycles) is not int or max_cycles < 0:
        raise GofileError("INVALID_INPUT", "max_cycles must be a non-negative integer")
    root = Path(source_dir).resolve()
    if not root.is_dir():
        raise GofileError("INVALID_INPUT", "Watch source must be an existing directory")
    client.require_owner()

    last_sig: Optional[_Signature] = None
    cycles = 0
    sync_runs = 0
    total_uploaded = 0
    errors = 0
    last_error: Optional[str] = None

    while True:
        if stop_event is not None and stop_event.is_set():
            break
        try:
            cur_sig = _tree_stat_signature(root, **selection)
            if last_sig is None or cur_sig != last_sig:
                res = sync_push(
                    client,
                    root,
                    folder_id,
                    workers=workers,
                    hash_cache=hash_cache,
                    **selection,
                )
                last_sig = cur_sig
                sync_runs += 1
                total_uploaded += int(res.get("uploaded") or 0)
                if on_sync is not None:
                    on_sync(res)
        except (GofileError, OSError) as exc:
            if max_cycles != 0:
                raise
            errors += 1
            last_error = error_summary(exc)
            if on_error is not None:
                on_error(exc)
        cycles += 1
        if max_cycles > 0 and cycles >= max_cycles:
            break
        if stop_event is not None:
            if stop_event.wait(timeout=interval):
                break
        else:
            time.sleep(interval)

    return {
        "ok": True,
        "source": str(root),
        "folder_id": folder_id,
        "cycles": cycles,
        "sync_runs": sync_runs,
        "total_uploaded": total_uploaded,
        "errors": errors,
        "last_error": last_error,
    }
