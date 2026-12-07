"""Opt-in local download jobs. No daemon, stored credentials or remote mutations.

Run with python -m gofile_tool.jobs.download_queue --help. Existing gft contracts
and the upload ledger are unchanged. Cancellation is cooperative, not a syscall kill.
"""

import argparse
import hashlib
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, NoReturn, Optional, Protocol, Sequence, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.jobs.journal import MAX_JOURNAL, Journal
from gofile_tool.transfers.limiter import _CancelSignal
from gofile_tool.transfers.planning import select_files

_ID = re.compile(r"[0-9a-f]{32}")
_STATES = {"queued", "running", "done", "failed", "interrupted", "cancelled"}
_BINDING = re.compile(r"[0-9a-f]{64}")


class _Client(Protocol):
    token: Optional[str]
    cancel_event: Optional[_CancelSignal]

    def download(self, code: str, outdir: str, **kwargs: Any) -> list[dict[str, Any]]: ...


class _Cancellation:
    def __init__(self, marker: Path, previous: Optional[_CancelSignal]) -> None:
        self.marker, self.previous = marker, previous

    def is_set(self) -> bool:
        return os.path.lexists(self.marker) or (
            self.previous is not None and self.previous.is_set()
        )


def _valid_binding(value: object) -> bool:
    return value is None or (isinstance(value, str) and _BINDING.fullmatch(value) is not None)


def _validate_identity(state: dict[str, Any], identifier: str) -> None:
    if (
        type(state.get("version")) is not int
        or state.get("version") != 1
        or state.get("kind") != "download-queue"
        or state.get("id") != identifier
        or not isinstance(state.get("status"), str)
        or state.get("status") not in _STATES
        or type(state.get("attempts")) is not int
        or state["attempts"] < 0
        or "account_binding" not in state
        or not _valid_binding(state["account_binding"])
    ):
        raise GofileError("INVALID_INPUT", "Invalid download job state")
    if normalize_code(state.get("code")) != state["code"]:
        raise GofileError("INVALID_INPUT", "Invalid download job code")


MAX_QUEUE_JOBS = 1_000_000
MAX_QUEUE_WORKERS = 1024
MAX_DRAIN_JOBS = 128


def _validate_jobs(jobs: int, action: str = "drain") -> None:
    """Apply the one `--jobs` bound shared by every queue action that accepts it."""
    if not isinstance(jobs, int) or isinstance(jobs, bool) or not 1 <= jobs <= MAX_DRAIN_JOBS:
        raise GofileError("INVALID_INPUT", f"{action} jobs must be 1..{MAX_DRAIN_JOBS}")


class _JobClientView:
    """Per-job client proxy isolating cooperative `cancel_event` across concurrent drain jobs."""

    def __init__(self, base: _Client) -> None:
        self._base = base
        self.token: Optional[str] = base.token
        self.cancel_event: Optional[_CancelSignal] = base.cancel_event

    def download(self, code: str, outdir: str, **kwargs: Any) -> list[dict[str, Any]]:
        return self._base.download(code, outdir, **kwargs)


def _validate_options(state: dict[str, Any]) -> None:
    if (
        not isinstance(state.get("out"), str)
        or "\0" in state["out"]
        or not Path(state["out"]).is_absolute()
        or type(state.get("workers")) is not int
        or not 1 <= state["workers"] <= MAX_QUEUE_WORKERS
        or type(state.get("verify")) is not bool
        or not isinstance(state.get("selection"), dict)
        or set(state["selection"]) - {"include", "exclude", "min_size", "max_size", "max_files"}
        or any(
            state["selection"].get(k) is not None and not isinstance(state["selection"][k], str)
            for k in ("include", "exclude")
        )
    ):
        raise GofileError("INVALID_INPUT", "Invalid download job state")
    select_files([], **state["selection"])


def _validate(state: Optional[dict[str, Any]], identifier: str) -> dict[str, Any]:
    if state is None:
        raise GofileError("NOT_FOUND", "No download job found")
    _validate_identity(state, identifier)
    _validate_options(state)
    return state


def _publish_job(store: SafeStore, state: dict[str, Any]) -> None:
    """Publish a complete initial journal under the held index lock.

    Process death can leave ignored .enqueue-* directories, not partially visible
    jobs. Do not recursively delete orphan data or silently hide broken final jobs.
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
        code = normalize_code(code)
        if (
            type(workers) is not int
            or not 1 <= workers <= MAX_QUEUE_WORKERS
            or type(verify) is not bool
        ):
            raise GofileError("INVALID_INPUT", "Invalid download job options")
        state: dict[str, Any] = dict(
            version=1,
            kind="download-queue",
            id=uuid.uuid4().hex,
            code=code,
            out=str(Path(output).absolute()),
            workers=workers,
            verify=verify,
            selection=selection,
            status="queued",
            attempts=0,
            account_binding=None,
        )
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
            ran: list[dict[str, Any]] = []
            for job in items:
                ran.append(self.run(job["id"], client, resume=resume, password=password))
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
        state = self.status(identifier)
        if state["status"] == "done":
            return dict(id=identifier, status="done")
        with SafeStore(self._path(identifier), {"name": "cancel"}) as store:
            if store.size() is None:
                with store.open("", "xb") as stream:
                    stream.flush()
                    os.fsync(stream.fileno())
            if store.dir_fd is not None:
                os.fsync(store.dir_fd)
        return dict(id=identifier, status="cancel_requested")

    def run(
        self,
        identifier: str,
        client: _Client,
        *,
        resume: bool = False,
        password: Optional[str] = None,
    ) -> dict[str, Any]:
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


def _execute_job(
    state: dict[str, Any],
    client: _Client,
    journal: Journal,
    signal: _Cancellation,
    password: Optional[str],
    binding: str,
) -> dict[str, Any]:
    previous = client.cancel_event
    try:
        client.cancel_event = signal
        state.update(status="running", account_binding=binding, attempts=state["attempts"] + 1)
        journal.write(state)
        files = client.download(
            state["code"],
            state["out"],
            workers=state["workers"],
            verify=state["verify"],
            password=password,
            **state["selection"],
        )
        failed = sum(f.get("ok") is not True for f in files)
        state.update(
            status="cancelled" if signal.is_set() else "failed" if failed else "done",
            summary=dict(total=len(files), failed=failed),
        )
        journal.write(state)
    except BaseException:
        state.update(status="interrupted")
        try:
            journal.write(state)
        except (GofileError, OSError):
            # Best effort only: never replace the authoritative transfer/interrupt
            # exception with a secondary failure to record it.
            pass
        raise
    finally:
        client.cancel_event = previous
    return state


class _QueueParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise GofileError("INVALID_INPUT", message)


def queue_parser() -> argparse.ArgumentParser:
    parser = _QueueParser(prog="gft queue", description=__doc__)
    parser.add_argument("action", choices=["add", "list", "status", "cancel", "run", "drain"])
    parser.add_argument("target", nargs="?")
    parser.add_argument("--queue-dir", required=True)
    parser.add_argument("--out", default=".")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--jobs",
        type=int,
        default=1,
        help=f"drain: parallel jobs, 1..{MAX_DRAIN_JOBS}; run executes exactly one job",
    )
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit-rate", type=float, default=0)
    parser.add_argument("--deadline", type=float, default=7200)
    parser.add_argument("--token-file")
    parser.add_argument(
        "--auth-mode", choices=["browser", "quickjs", "auto", "api"], default="auto"
    )
    parser.add_argument("--proxy")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = queue_parser()
    try:
        args = parser.parse_args(argv)
        if (
            args.token_file or args.resume or args.proxy or args.auth_mode != "auto"
        ) and args.action not in ("run", "drain"):
            raise GofileError(
                "INVALID_INPUT", "Token import and execution options require run or drain"
            )
        if args.action in ("run", "drain"):
            _validate_jobs(args.jobs, args.action)
            if args.action == "run" and args.jobs != 1:
                raise GofileError(
                    "INVALID_INPUT", "queue run executes exactly one job; --jobs applies to drain"
                )
        queue = DownloadQueue(args.queue_dir)
        data: object
        if args.action == "add":
            data = queue.add(args.target, args.out, workers=args.workers)
        elif args.action == "list":
            data = queue.list()
        elif args.action == "status":
            data = queue.status(args.target)
        elif args.action == "cancel":
            data = queue.cancel(args.target)
        else:
            from gofile_tool import Gofile
            from gofile_tool.authentication.token_file import read_token_file

            token = read_token_file(args.token_file) if args.token_file else None
            client = Gofile(
                token=token,
                limit_rate=args.limit_rate,
                deadline=args.deadline,
                auth_mode=args.auth_mode,
                proxy=args.proxy,
            )
            if args.action == "drain":
                data = queue.drain(client, resume=args.resume, jobs=args.jobs)
                if isinstance(data, dict) and data.get("failed", 0) > 0:
                    raise GofileError(
                        "PARTIAL_FAILURE", "One or more queued download jobs did not complete"
                    )
            else:
                data = queue.run(args.target, client, resume=args.resume)
                if data["status"] != "done":
                    raise GofileError(
                        "PARTIAL_FAILURE", "Download job did not complete; inspect status"
                    )
        print(json.dumps(dict(queue_schema_version=1, ok=True, data=data), sort_keys=True))
        return 0
    except (GofileError, OSError) as error:
        if isinstance(error, GofileError):
            code = error.code
            message = error.as_dict()["message"]
            rc = error.exit_code
        else:
            code = "FILESYSTEM_ERROR"
            message = "Queue filesystem operation failed"
            rc = 1
        print(
            json.dumps(
                dict(queue_schema_version=1, ok=False, error=dict(code=code, message=message))
            )
        )
        return rc


if __name__ == "__main__":
    raise SystemExit(main())
