"""DAG-capable directory upload executor with durable JSON/SQLite-WAL mutation ledgers.

Supports sequential (`workers=1`) and concurrent (`workers=2..64`) execution while
maintaining non-replay guarantees via per-mutation `inflight` tracking and optional
pre-resume remote reconciliation (`reconcile=True`).
"""

import hashlib
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Mapping, Optional, Protocol, Union, cast

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.filesystem.source import hashes, open_source, unchanged
from gofile_tool.jobs.journal import SQLiteJournal, open_journal
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.upload_plan import plan_upload

MAX_DURABLE_FILES = 10_000_000
MAX_UPLOAD_WORKERS = 256


class _UploadTreeClient(Protocol):
    token: Optional[str]
    deadline: float

    def require_owner(self) -> None: ...

    def remaining(self, end: float) -> object: ...

    def info(self, code: str, *, _end: float) -> dict[str, Any]: ...

    def request(self, method: str, path: str, *, end: float, json: object) -> dict[str, Any]: ...

    def upload(
        self,
        path: Path,
        *,
        folder_id: str,
        _end: float,
        expected: Mapping[str, int],
    ) -> dict[str, Any]: ...


def _validate_history(state: Mapping[str, Any], prepared: Mapping[str, Mapping[str, Any]]) -> None:
    directories = state["directories"]
    for path, identifier in directories.items():
        normalize_code(identifier)
        if path and path.rpartition("/")[0] not in directories:
            raise GofileError("INVALID_INPUT", "Job directory ledger has an orphan")
    for path, record in state["files"].items():
        if (
            not isinstance(record, dict)
            or type(record.get("size")) is not int
            or any(record.get(key) != prepared[path][key] for key in ("sha256", "md5", "size"))
        ):
            raise GofileError("INVALID_INPUT", "Job file history is invalid")
        if record.get("state") not in ("pending", "done"):
            raise GofileError("INVALID_INPUT", "Unknown job file state")
        if record["state"] == "done":
            normalize_code(record.get("id"))


def _verify_completed(
    client: _UploadTreeClient,
    record: Mapping[str, Any],
    expected: Mapping[str, Any],
    end: float,
) -> None:
    remote = client.info(normalize_code(record["id"]), _end=end)["data"]
    remote_size = remote.get("size")
    if (
        remote.get("id") != record["id"]
        or remote.get("type") != "file"
        or not isinstance(remote_size, int)
        or isinstance(remote_size, bool)
        or remote_size != expected["size"]
        or remote.get("md5") != expected["md5"]
        or remote.get("canAccess") is False
        or remote.get("isFrozen")
    ):
        raise GofileError("INTEGRITY_ERROR", "Completed remote file no longer verifies")


def _checkpoint(
    journal: Any,
    state: Mapping[str, Any],
    *,
    file_done: Optional[tuple[str, str]] = None,
    dir_done: Optional[tuple[str, str]] = None,
) -> None:
    if isinstance(journal, SQLiteJournal):
        if dir_done is not None:
            journal.mark_directory(dir_done[0], dir_done[1], state.get("inflight"))
        elif file_done is not None:
            journal.mark_file_done(file_done[0], file_done[1], state.get("inflight"))
        else:
            journal.mark_inflight(state.get("inflight"))
    else:
        journal.write(state)


def _create_folder_remote(client: _UploadTreeClient, parent_id: str, name: str, end: float) -> str:
    response = client.request(
        "POST",
        "/contents/createFolder",
        end=end,
        json={"parentFolderId": normalize_code(parent_id), "folderName": name, "public": False},
    )
    folder_data = response.get("data")
    if not isinstance(folder_data, dict):
        raise GofileError("SCHEMA_ERROR", "Folder creation response is malformed")
    folder = folder_data.get("id")
    if not isinstance(folder, str) or not folder:
        raise GofileError("SCHEMA_ERROR", "Folder creation response has no ID")
    return normalize_code(folder)


def upload_tree(
    client: _UploadTreeClient,
    source: Union[str, os.PathLike[str]],
    destination: Optional[str],
    job_dir: Optional[Union[str, os.PathLike[str]]],
    *,
    resume: bool = False,
    workers: int = 1,
    reconcile: bool = False,
    journal_backend: str = "json",
    **selection: Any,
) -> dict[str, Any]:
    client.require_owner()
    if (
        not isinstance(workers, int)
        or isinstance(workers, bool)
        or not 1 <= workers <= MAX_UPLOAD_WORKERS
    ):
        raise GofileError("INVALID_INPUT", f"upload workers must be 1..{MAX_UPLOAD_WORKERS}")
    if not destination:
        raise GofileError(
            "INVALID_INPUT",
            "A destination folder ID is required for recursive upload (--folder-id)",
        )
    destination = normalize_code(destination)
    if not job_dir or not Path(source).is_dir():
        raise GofileError(
            "INVALID_INPUT", "Directory upload requires a source directory and --job-dir"
        )
    root, job = Path(source).absolute(), Path(job_dir).resolve()
    if job == root.resolve() or root.resolve() in job.parents:
        raise GofileError("INVALID_INPUT", "Job directory must be outside the upload source")
    end = time.monotonic() + client.deadline
    plan = plan_upload(root, recursive=True, **selection)
    if plan["total"] > MAX_DURABLE_FILES:
        raise GofileError(
            "INVALID_INPUT", f"A durable upload job is limited to {MAX_DURABLE_FILES} files"
        )

    def _hash_item(item: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
        with open_source(root / item["path"]) as stream:
            expected = cast(dict[str, int], dict(item["source_identity"], size=item["size"]))
            unchanged(stream, expected)
            digest = hashes(stream, end, client.remaining)
            unchanged(stream, expected)
        return str(item["path"]), dict(digest, size=item["size"], state="pending")

    prepared: dict[str, dict[str, Any]] = {}
    if workers > 1 and len(plan["files"]) > 1:
        hash_workers = min(workers, os.cpu_count() or 4, 32, len(plan["files"]))
        with ThreadPoolExecutor(max_workers=hash_workers) as hash_pool:
            for p_rel, rec_val in hash_pool.map(_hash_item, plan["files"]):
                prepared[p_rel] = rec_val
    else:
        for item in plan["files"]:
            p_rel, rec_val = _hash_item(item)
            prepared[p_rel] = rec_val
    binding = hashlib.sha256(
        json.dumps(
            {
                "source": str(root),
                "destination": destination,
                "plan": plan,
                "account": hashlib.sha256(cast(str, client.token).encode()).hexdigest(),
                "hashes": prepared,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()

    if resume and reconcile:
        from gofile_tool.jobs.reconcile import reconcile_upload_job

        reconcile_upload_job(cast(Any, client), job, apply=True, _end=end)

    with open_journal(job, backend=journal_backend) as journal:
        previous = journal.read()
        state: dict[str, Any]
        if resume:
            if previous is None or previous.get("binding") != binding:
                raise GofileError(
                    "INVALID_INPUT", "Job source, content, account or destination changed"
                )
            state = previous
            directories = state.get("directories")
            if (
                not isinstance(directories, dict)
                or directories.get("") != destination
                or set(directories) - {"", *plan["directories"]}
            ):
                raise GofileError("INVALID_INPUT", "Job directory ledger is invalid")
            if "inflight" not in state or state["inflight"] is not None:
                raise GofileError(
                    "PARTIAL_FAILURE",
                    "Uncertain mutation requires manual reconciliation (or --reconcile); no replay",
                )
            if not isinstance(state.get("files"), dict) or set(state["files"]) != set(prepared):
                raise GofileError("INVALID_INPUT", "Job file ledger is invalid")
        else:
            if previous is not None:
                raise GofileError(
                    "COLLISION", "Job already exists; use --resume or a new directory"
                )
            state = dict(
                version=1,
                binding=binding,
                directories={"": destination},
                files=prepared,
                inflight=None,
            )
            journal.write(state)

        results: list[dict[str, Any]] = []
        try:
            _validate_history(state, prepared)
            remote_root = client.info(destination, _end=end)["data"]
            if remote_root.get("type") != "folder":
                raise GofileError("INVALID_INPUT", "Upload destination must be a folder")
            for path, record in state["files"].items():
                if record["state"] == "done":
                    _verify_completed(client, record, prepared[path], end)

            if workers == 1:
                for directory in plan["directories"]:
                    if directory in state["directories"]:
                        continue
                    parent, _, name = directory.rpartition("/")
                    state["inflight"] = {"kind": "mkdir", "path": directory}
                    _checkpoint(journal, state)
                    folder_id = _create_folder_remote(
                        client, state["directories"][parent], name, end
                    )
                    state["directories"][directory] = folder_id
                    state["inflight"] = None
                    _checkpoint(journal, state, dir_done=(directory, folder_id))
                for item in plan["files"]:
                    path = item["path"]
                    record = state["files"][path]
                    if record["state"] == "done":
                        results.append(dict(file=path, ok=True, skipped=True, file_id=record["id"]))
                        continue
                    state["inflight"] = {"kind": "upload", "path": path}
                    _checkpoint(journal, state)
                    parent = path.rpartition("/")[0]
                    result = client.upload(
                        root / path,
                        folder_id=normalize_code(state["directories"][parent]),
                        _end=end,
                        expected=cast(
                            dict[str, int], dict(item["source_identity"], size=item["size"])
                        ),
                    )
                    if (
                        not result.get("verified_remote")
                        or result.get("sha256") != prepared[path]["sha256"]
                    ):
                        raise GofileError(
                            "INTEGRITY_ERROR", "Remote upload not verified; reconciliation required"
                        )
                    fid = normalize_code(result["file_id"])
                    record.update(state="done", id=fid)
                    state["inflight"] = None
                    _checkpoint(journal, state, file_done=(path, fid))
                    results.append(dict(result, file=path))
            else:
                # Parallel DAG execution: BFS level-by-level mkdir, then concurrent file pool.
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

                    with ThreadPoolExecutor(max_workers=min(workers, len(level_dirs))) as pool:
                        list(pool.map(_mkdir_task, level_dirs))

                ordered_results: dict[str, dict[str, Any]] = {}
                pending_items = []
                for item in plan["files"]:
                    p = item["path"]
                    rec = state["files"][p]
                    if rec["state"] == "done":
                        ordered_results[p] = dict(file=p, ok=True, skipped=True, file_id=rec["id"])
                    else:
                        pending_items.append(item)

                first_error: list[BaseException] = []

                def _upload_task(item: Mapping[str, Any]) -> None:
                    p = str(item["path"])
                    parent = p.rpartition("/")[0]
                    try:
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
                            expected=cast(
                                dict[str, int], dict(item["source_identity"], size=item["size"])
                            ),
                        )
                        if (
                            not res.get("verified_remote")
                            or res.get("sha256") != prepared[p]["sha256"]
                        ):
                            raise GofileError(
                                "INTEGRITY_ERROR",
                                "Remote upload not verified; reconciliation required",
                            )
                        fid = normalize_code(res["file_id"])
                        with lock:
                            state["files"][p].update(state="done", id=fid)
                            active.pop(f"upload:{p}", None)
                            _sync_inflight()
                            _checkpoint(journal, state, file_done=(p, fid))
                            ordered_results[p] = dict(res, file=p)
                    except BaseException as exc:
                        with lock:
                            if not first_error:
                                first_error.append(exc)

                if pending_items:
                    controller = transfer_window(client, min(workers, len(pending_items)))
                    with ThreadPoolExecutor(max_workers=min(workers, len(pending_items))) as pool:
                        list(pool.map(_upload_task, pending_items))
                for item in plan["files"]:
                    if item["path"] in ordered_results:
                        results.append(ordered_results[item["path"]])
                if first_error:
                    raise first_error[0]
        except (GofileError, OSError) as error:
            if isinstance(error, OSError):
                error = GofileError(
                    "FILESYSTEM_ERROR", "Job persistence failed; completion may be unknown"
                )
            return dict(
                files=results,
                total=plan["total"],
                completed=len(results),
                failed=1,
                inflight=state.get("inflight"),
                error=error.as_dict(),
                job_dir=str(job),
            )
        return dict(
            files=results, total=plan["total"], completed=len(results), failed=0, job_dir=str(job)
        )
