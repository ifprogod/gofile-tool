"""On-disk job queue: add, status, list, drain, cancel, and run."""

import hashlib
import json
import os
import uuid
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.jobs.journal import MAX_JOURNAL, Journal

from .execute import _execute_job
from .model import (
    _ID,
    MAX_QUEUE_JOBS,
    MAX_QUEUE_WORKERS,
    _Cancellation,
    _Client,
    _JobClientView,
    _validate,
    _validate_jobs,
)


def _publish_job(store: SafeStore, state: dict[str, Any]) -> None:
    """Publish a complete initial journal under the held index lock.

    Process death can leave ignored `.enqueue-*` directories, not partially visible jobs; orphan
    data is not deleted recursively, and broken final jobs are not silently hidden.
    """
    identifier = state["id"]
    kwargs = {"dir_fd": store.dir_fd} if store.dir_fd is not None else {}
    target = identifier if store.dir_fd is not None else str(store.parent / identifier)
    try:
        os.stat(target, follow_symlinks=False, **kwargs)
    except FileNotFoundError:
        pass
    else:
        raise GofileError("COLLISION", "Download job ID already exists")
    staging = ".enqueue-" + identifier
    os.mkdir(staging if store.dir_fd is not None else store.parent / staging, 0o700, **kwargs)
    with Journal(store.parent / staging) as journal:
        journal.write(state)
    if store.dir_fd is not None:
        os.rename(staging, identifier, src_dir_fd=store.dir_fd, dst_dir_fd=store.dir_fd)
        os.fsync(store.dir_fd)
    else:
        os.rename(store.parent / staging, store.parent / identifier)


class DownloadQueue:
    """Persistent on-disk queue of download jobs."""

    def __init__(self, directory: Union[str, os.PathLike[str]]) -> None:
        self.root = Path(directory).absolute()

    def _path(self, identifier: str) -> Path:
        if not isinstance(identifier, str) or not _ID.fullmatch(identifier):
            raise GofileError("INVALID_INPUT", "Job ID must be 32 lowercase hexadecimal characters")
        path = self.root / identifier
        if path.is_symlink():
            raise GofileError("UNSAFE_PATH", "Symlink download job rejected")
        if not path.is_dir():
            raise GofileError("NOT_FOUND", "Download job directory not found")
        return path

    def add(
        self, code: str, output: str, *, workers: int = 4, verify: bool = True, **selection: Any
    ) -> dict[str, Any]:
        """Validate and persist one queued download job and return its state."""
        code = normalize_code(code)
        if (
            type(workers) is not int
            or not 1 <= workers <= MAX_QUEUE_WORKERS
            or type(verify) is not bool
        ):
            raise GofileError("INVALID_INPUT", "Invalid download job options")
        state: dict[str, Any] = {
            "version": 1,
            "kind": "download-queue",
            "id": uuid.uuid4().hex,
            "code": code,
            "out": str(Path(output).absolute()),
            "workers": workers,
            "verify": verify,
            "selection": selection,
            "status": "queued",
            "attempts": 0,
            "account_binding": None,
        }
        _validate(state, state["id"])
        # Index lock serializes enqueue and bounds the number of persisted jobs.
        with SafeStore(self.root, {"name": "queue-index"}) as store:
            entries = os.listdir(store.dir_fd if store.dir_fd is not None else self.root)
            if sum(bool(_ID.fullmatch(name)) for name in entries) >= MAX_QUEUE_JOBS:
                raise GofileError(
                    "INVALID_INPUT", f"Download queue is limited to {MAX_QUEUE_JOBS} jobs"
                )
            _publish_job(store, state)
        return state

    def status(self, identifier: str) -> dict[str, Any]:
        """Return the validated state of one queued job."""
        path = self._path(identifier)
        # Writer uses atomic manifest replacement. A distinct read lock permits
        # complete old-or-new snapshots while the runner owns its execution lock.
        with SafeStore(path, {"name": "state.part.json"}) as store:
            try:
                with store.open() as stream:
                    raw = stream.read(MAX_JOURNAL + 1)
            except FileNotFoundError:
                raise GofileError("NOT_FOUND", "No download job found") from None
        try:
            if len(raw) > MAX_JOURNAL:
                raise ValueError("oversized")
            state = json.loads(raw)
        except (ValueError, RecursionError):
            raise GofileError("INVALID_INPUT", "Download job snapshot is corrupt") from None
        if not isinstance(state, dict):
            raise GofileError("INVALID_INPUT", "Invalid download job snapshot")
        return _validate(state, identifier)

    def list(self) -> list[dict[str, Any]]:
        """Return the validated state of every queued job, sorted by id."""
        if not self.root.exists():
            return []
        with SafeStore(self.root, {"name": "queue-index"}) as store:
            entries = os.listdir(store.dir_fd if store.dir_fd is not None else self.root)
            identifiers = sorted(name for name in entries if _ID.fullmatch(name))
            if len(identifiers) > MAX_QUEUE_JOBS:
                raise GofileError("INVALID_INPUT", f"Download queue exceeds {MAX_QUEUE_JOBS} jobs")
            return [self.status(identifier) for identifier in identifiers]

    def drain(
        self,
        client: _Client,
        *,
        resume: bool = False,
        password: Optional[str] = None,
        jobs: int = 1,
    ) -> dict[str, Any]:
        """Run all queued jobs (plus interrupted/failed when `resume=True`), optionally in parallel."""
        _validate_jobs(jobs)
        eligible = {"queued"} | ({"interrupted", "failed"} if resume else set())
        items = [j for j in self.list() if j["status"] in eligible]
        if jobs == 1 or len(items) <= 1:
            ran: list[dict[str, Any]] = [
                self.run(job["id"], client, resume=resume, password=password) for job in items
            ]
        else:
            from concurrent.futures import ThreadPoolExecutor

            def _run_item(job_item: dict[str, Any]) -> dict[str, Any]:
                view = _JobClientView(client)
                return self.run(job_item["id"], view, resume=resume, password=password)

            with ThreadPoolExecutor(max_workers=min(jobs, len(items))) as pool:
                ran = list(pool.map(_run_item, items))
        failed = sum(1 for out in ran if out["status"] != "done")
        return {"total": len(ran), "completed": len(ran) - failed, "failed": failed, "jobs": ran}

    def cancel(self, identifier: str) -> dict[str, str]:
        """Request cancellation of one unfinished job and return its new status."""
        state = self.status(identifier)
        if state["status"] == "done":
            return {"id": identifier, "status": "done"}
        with SafeStore(self._path(identifier), {"name": "cancel"}) as store:
            if store.size() is None:
                with store.open("", "xb") as stream:
                    stream.flush()
                    os.fsync(stream.fileno())
            if store.dir_fd is not None:
                os.fsync(store.dir_fd)
        return {"id": identifier, "status": "cancel_requested"}

    def run(
        self,
        identifier: str,
        client: _Client,
        *,
        resume: bool = False,
        password: Optional[str] = None,
    ) -> dict[str, Any]:
        """Run or resume one queued job for the client's account and return its final state."""
        if not isinstance(client.token, str) or not client.token:
            raise GofileError("AUTH_REQUIRED", "Queue execution requires an explicit account token")
        path = self._path(identifier)
        binding = hashlib.sha256(client.token.encode()).hexdigest()
        with Journal(path) as journal:
            state = _validate(journal.read(), identifier)
            if state["account_binding"] not in (None, binding):
                raise GofileError("AUTH_REQUIRED", "Download job belongs to a different account")
            if state["status"] == "done" and not resume:
                return state
            if state["status"] != "queued" and not resume:
                raise GofileError(
                    "INVALID_INPUT", "Interrupted or completed jobs require explicit resume"
                )
            if resume:
                with SafeStore(path, {"name": "cancel"}) as control:
                    control.remove("")
            signal = _Cancellation(path / "cancel", client.cancel_event)
            if signal.is_set():
                state.update(status="cancelled")
                journal.write(state)
                return state
            return _execute_job(state, client, journal, signal, password, binding)
