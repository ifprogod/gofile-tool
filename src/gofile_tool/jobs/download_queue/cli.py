"""Command-line parser and entry point of the download queue."""

import argparse
import json
import signal
import sys
import threading
from collections.abc import Sequence
from typing import Any, NoReturn, Optional

from gofile_tool.cli.parser.help_format import GftHelpFormatter
from gofile_tool.errors import GofileError

from .model import MAX_DRAIN_JOBS, _validate_jobs
from .queue import DownloadQueue


class _QueueParser(argparse.ArgumentParser):
    formatter_class = GftHelpFormatter

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # `argparse.ArgumentParser.__init__` copies `formatter_class` onto the instance, so a
        # class attribute alone would be ignored; inject it before the base constructor runs.
        kwargs.setdefault("formatter_class", GftHelpFormatter)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> NoReturn:
        """Reject invalid arguments with `GofileError` instead of exiting."""

        raise GofileError("INVALID_INPUT", message)


def queue_parser() -> argparse.ArgumentParser:
    """Build the `gft queue` parser for the persistent download queue."""
    parser = _QueueParser(
        prog="gft queue",
        description=__doc__,
        epilog="Example: gft queue add CONTENT_ID --queue-dir ./queue --json",
    )
    parser.add_argument(
        "action",
        choices=["add", "list", "status", "cancel", "run", "drain", "worker"],
        help="queue operation to run",
    )
    parser.add_argument(
        "target", nargs="?", help="content ID, direct URL, or queue job ID, depending on the action"
    )
    parser.add_argument(
        "--queue-dir", required=True, help="private directory that holds the queue state"
    )
    parser.add_argument("--out", default=".", help="destination directory or file")
    parser.add_argument(
        "--resume", action="store_true", help="resume partial downloads instead of restarting"
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=1,
        help=f"drain: parallel jobs, 1..{MAX_DRAIN_JOBS}; run executes exactly one job",
    )
    parser.add_argument(
        "--workers", type=int, default=4, help="parallel files per job, 1..1024 (default 4)"
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=None,
        help="worker polling interval in seconds (default 5)",
    )
    parser.add_argument(
        "--limit-rate", type=float, default=0, help="shared payload bytes/sec, 0 unlimited"
    )
    parser.add_argument(
        "--deadline", type=float, default=7200, help="cooperative whole-run seconds, default 7200"
    )
    parser.add_argument(
        "--token-file", help="private existing account token; otherwise GOFILE_TOKEN"
    )
    parser.add_argument(
        "--auth-mode",
        choices=["browser", "quickjs", "auto", "api"],
        default="auto",
        help="credential source: browser cookie, quickjs replay, auto probe, or api",
    )
    parser.add_argument("--proxy", help="HTTP(S) proxy URL")
    # Global contract flags: every command accepts --json, and the queue parser is
    # reached before the shared parser, so it declares the flag itself.
    parser.add_argument("--json", action="store_true", help="print the stable JSON envelope")
    return parser


def _json_requested(argv: Optional[Sequence[str]]) -> bool:
    """Report whether `--json` appears in argv before parsing has succeeded."""
    return bool(argv) and "--json" in list(argv or ())


def _render_job_table(jobs: Any, stream: Any) -> None:
    """Print queued jobs as an ID/status/target table."""
    rows = jobs if isinstance(jobs, list) else []
    if not rows:
        stream.write("No queued download jobs.\n")
        return
    stream.write(f"{'ID':32}  {'STATUS':16}  TARGET\n")
    for job in rows:
        state = job if isinstance(job, dict) else {}
        stream.write(
            f"{str(state.get('id', '')):32}  {str(state.get('status', '')):16}  "
            f"{state.get('code', '')}\n"
        )
    noun = "job" if len(rows) == 1 else "jobs"
    stream.write(f"{len(rows)} {noun}\n")


def _render_key_values(data: Any, stream: Any) -> None:
    """Print a mapping as one `key: value` line per key."""
    if isinstance(data, dict):
        for key in sorted(data):
            stream.write(f"{key}: {data[key]}\n")
        return
    stream.write(f"{data}\n")


def _render_human(action: str, data: Any, stream: Any) -> None:
    """Print one queue action for a terminal: a job table, or key/value lines."""
    if action == "list":
        _render_job_table(data, stream)
        return
    _render_key_values(data, stream)


def _emit(envelope: dict[str, Any], *, json_mode: bool, action: Optional[str]) -> None:
    """Print the envelope as JSON, or a terminal-friendly rendering of its payload."""
    if json_mode or not sys.stdout.isatty():
        print(json.dumps(envelope, sort_keys=True))
        return
    if not envelope["ok"]:
        error = envelope["error"] or {}
        print(f"{error.get('code')}: {error.get('message')}", file=sys.stderr)
        return
    _render_human(action or "", envelope["data"].get("result"), sys.stdout)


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


def _validate_execution_options(args: argparse.Namespace) -> None:
    """Reject execution-only flags on actions that cannot use them."""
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


def _validate_action_target(args: argparse.Namespace) -> None:
    """Reject a missing job id and out-of-range parallel job counts."""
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


def _validate_queue_args(args: argparse.Namespace) -> None:
    """Reject option/action combinations that cannot mean anything."""
    _validate_execution_options(args)
    _validate_action_target(args)


def _run_queue_action(args: argparse.Namespace, queue: DownloadQueue) -> object:
    """Run one action that needs no network client."""
    if args.action == "add":
        return queue.add(args.target, args.out, workers=args.workers)
    if args.action == "list":
        return queue.list()
    if args.action == "status":
        return queue.status(args.target)
    return queue.cancel(args.target)


def _run_queued_transfer(args: argparse.Namespace, queue: DownloadQueue) -> object:
    """Run `run`, `drain`, or `worker` through one authenticated client."""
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
    try:
        if args.action == "worker":
            poll = args.poll_interval if args.poll_interval is not None else 5.0
            return _run_worker(queue, client, poll)
        if args.action == "drain":
            drained = queue.drain(client, resume=args.resume, jobs=args.jobs)
            if isinstance(drained, dict) and drained.get("failed", 0) > 0:
                raise GofileError(
                    "PARTIAL_FAILURE", "One or more queued download jobs did not complete"
                )
            return drained
        ran = queue.run(args.target, client, resume=args.resume)
        if ran["status"] != "done":
            raise GofileError("PARTIAL_FAILURE", "Download job did not complete; inspect status")
        return ran
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            close()


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run one queue action, print the envelope v1 result, and return the exit code."""
    parser = queue_parser()
    action: Optional[str] = None
    try:
        args = parser.parse_args(argv)
        action = args.action
        _validate_queue_args(args)
        queue = DownloadQueue(args.queue_dir)
        if args.action in ("run", "drain", "worker"):
            data = _run_queued_transfer(args, queue)
        else:
            data = _run_queue_action(args, queue)
        envelope = {
            "schema_version": "1",
            "ok": True,
            "command": "queue",
            "data": {"queue_schema_version": 1, "action": action, "result": data},
            "error": None,
            "warnings": [],
        }
        _emit(envelope, json_mode=bool(args.json), action=action)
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
        envelope = {
            "schema_version": "1",
            "ok": False,
            "command": "queue",
            "data": None,
            "error": {
                **(error.as_dict() if isinstance(error, GofileError) else {}),
                "code": code,
                "message": message,
            },
            "warnings": [],
        }
        _emit(envelope, json_mode=_json_requested(argv), action=action)
        return rc
