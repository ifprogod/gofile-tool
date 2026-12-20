"""Command-line parser and entry point of the download queue."""

import argparse
import json
import signal
import threading
from collections.abc import Sequence
from typing import Any, NoReturn, Optional

from gofile_tool.errors import GofileError

from .model import MAX_DRAIN_JOBS, _validate_jobs
from .queue import DownloadQueue


class _QueueParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        """Reject invalid arguments with `GofileError` instead of exiting."""
        raise GofileError("INVALID_INPUT", message)


def queue_parser() -> argparse.ArgumentParser:
    """Build the `gft queue` parser for the persistent download queue."""
    parser = _QueueParser(prog="gft queue", description=__doc__)
    parser.add_argument(
        "action", choices=["add", "list", "status", "cancel", "run", "drain", "worker"]
    )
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
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=None,
        help="worker polling interval in seconds (default 5)",
    )
    parser.add_argument("--limit-rate", type=float, default=0)
    parser.add_argument("--deadline", type=float, default=7200)
    parser.add_argument("--token-file")
    parser.add_argument(
        "--auth-mode", choices=["browser", "quickjs", "auto", "api"], default="auto"
    )
    parser.add_argument("--proxy")
    return parser


def _run_worker(queue: DownloadQueue, client: Any, poll_interval: float) -> dict[str, Any]:
    """Stop a foreground worker after its current job when SIGINT or SIGTERM arrives."""
    from .worker import run_worker

    stop = threading.Event()

    def request_stop(signum: int, frame: Any) -> None:
        stop.set()

    previous_int = signal.signal(signal.SIGINT, request_stop)
    try:
        previous_term = signal.signal(signal.SIGTERM, request_stop)
        try:
            return run_worker(queue, client, stop, poll_interval=poll_interval)
        finally:
            signal.signal(signal.SIGTERM, previous_term)
    finally:
        signal.signal(signal.SIGINT, previous_int)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run one queue action, print its JSON result, and return the exit code."""
    parser = queue_parser()
    try:
        args = parser.parse_args(argv)
        if (
            args.token_file or args.resume or args.proxy or args.auth_mode != "auto"
        ) and args.action not in ("run", "drain", "worker"):
            raise GofileError(
                "INVALID_INPUT", "Token import and execution options require run, drain, or worker"
            )
        if args.poll_interval is not None and args.action != "worker":
            raise GofileError("INVALID_INPUT", "--poll-interval requires worker")
        if args.action == "worker" and (args.resume or args.jobs != 1 or args.target is not None):
            raise GofileError(
                "INVALID_INPUT", "worker runs queued jobs serially; resume jobs explicitly"
            )
        if args.action in ("run", "drain"):
            _validate_jobs(args.jobs, args.action)
            if args.action == "run" and args.jobs != 1:
                raise GofileError(
                    "INVALID_INPUT", "queue run executes exactly one job; --jobs applies to drain"
                )
        if args.action in ("run", "status", "cancel") and args.target is None:
            raise GofileError(
                "INVALID_INPUT",
                f"queue {args.action}: JOB_ID required (see gft queue list)",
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
            if args.action == "worker":
                try:
                    data = _run_worker(
                        queue, client, args.poll_interval if args.poll_interval is not None else 5.0
                    )
                finally:
                    client.close()
            elif args.action == "drain":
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
        print(json.dumps({"queue_schema_version": 1, "ok": True, "data": data}, sort_keys=True))
        return 0
    except (GofileError, OSError) as error:
        if isinstance(error, GofileError):
            code = error.code
            message = error.as_dict()["message"]
            rc = error.exit_code
        else:
            # Keep the cause out of the envelope (no path/secret leaks) but use
            # the stable FILESYSTEM_ERROR exit code shared by every command.
            code = "FILESYSTEM_ERROR"
            message = "Queue filesystem operation failed"
            rc = GofileError("FILESYSTEM_ERROR", message).exit_code
        print(
            json.dumps(
                {
                    "queue_schema_version": 1,
                    "ok": False,
                    "error": {"code": code, "message": message},
                }
            )
        )
        return rc
