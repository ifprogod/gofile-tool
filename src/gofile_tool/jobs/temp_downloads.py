"""Opt-in download checks in private temporary directories, not a retention guarantee.

Run once manually or from an external scheduler. No accounts, daemon, retention
mutation or automatic schedule are created. Preview performs no network access.
"""

import argparse
import math
import os
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional, Sequence

from gofile_tool.cli.extended_commands import read_targets, selection_options
from gofile_tool.cli.output import emit, output_mode
from gofile_tool.cli.units import byte_rate, byte_size, duration
from gofile_tool.cli.vocabulary import FrontendParser
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.limiter import BandwidthLimiter, _CancelSignal

# Single source of truth for the `--jobs` / `--workers` bounds shown in help and enforced below.
MAX_JOBS = 256
MAX_WORKERS = 1024
MAX_COMBINED_WORKERS = 4096


class _RunSignal:
    def __init__(self, deadline: float) -> None:
        self.end = deadline
        self.event = threading.Event()

    def is_set(self) -> bool:
        return self.event.is_set() or time.monotonic() >= self.end


class _PayloadLimiter(BandwidthLimiter):
    """Share payload accounting and rate scheduling across independent clients.

    consume runs after an HTTP chunk has arrived. Admitted bytes are bounded;
    observed payload can exceed the budget by in-flight chunks. Wire overhead,
    metadata and browser traffic are not measured by this counter.
    """

    def __init__(self, args: argparse.Namespace, root: Path, signal: _RunSignal) -> None:
        super().__init__(args.limit_rate)
        self.maximum: Optional[int] = args.max_bytes
        self.root, self.signal = root, signal
        self.minimum_free: int = args.min_free_bytes
        self.observed = 0
        self.admitted = 0
        self.account_lock = threading.Lock()

    def consume(self, amount: int, end: float, cancel: Optional[_CancelSignal] = None) -> None:
        with self.account_lock:
            self.observed += amount
            if self.maximum is not None and self.admitted + amount > self.maximum:
                self.signal.event.set()
                raise GofileError("BUDGET_EXCEEDED", "Payload budget exceeded")
            if shutil.disk_usage(self.root).free < self.minimum_free + amount:
                self.signal.event.set()
                raise GofileError("INSUFFICIENT_SPACE", "Temporary storage safety margin reached")
            self.admitted += amount
        super().consume(amount, min(end, self.signal.end), cancel)

    def exhausted(self) -> bool:
        with self.account_lock:
            return self.maximum is not None and self.admitted >= self.maximum


def _parser() -> FrontendParser:
    parser = FrontendParser(
        prog="gft check",
        description="Download authorized content, verify it, then remove only this run's temporary payloads.",
        epilog="Default: offline preview. Execution requires --execute and an explicit byte budget or --unlimited. No retention guarantee.",
    )
    parser.add_argument("list_file", help="UTF-8 codes/URLs, one per line; up to 1000000 entries")
    parser.add_argument(
        "-n",
        "--dry-run",
        dest="execute",
        action="store_false",
        default=argparse.SUPPRESS,
        help="offline preview; override an earlier execute flag",
    )
    parser.add_argument(
        "-x", "--execute", action="store_true", help="opt in to actual network downloads"
    )
    budget = parser.add_mutually_exclusive_group()
    budget.add_argument(
        "-b",
        "--budget",
        "--max-bytes",
        dest="max_bytes",
        type=byte_size,
        help="shared admitted payload budget in bytes",
    )
    budget.add_argument(
        "-U", "--unlimited", action="store_true", help="explicitly accept no payload byte ceiling"
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=1,
        help=f"simultaneous links, 1..{MAX_JOBS}; default sequential",
    )
    parser.add_argument(
        "-w",
        "--workers",
        type=int,
        default=4,
        help=f"parallel files per link, 1..{MAX_WORKERS}; jobs*workers <={MAX_COMBINED_WORKERS}",
    )
    parser.add_argument(
        "--temp-root",
        type=Path,
        help="existing parent for private run directories; defaults to OS temp",
    )
    parser.add_argument(
        "--lock-dir",
        type=Path,
        default=Path.home() / ".cache/gofile-tool/download-checks",
        help="private persistent directory; same directory prevents overlapping runs",
    )
    parser.add_argument(
        "--min-free-bytes",
        type=byte_size,
        default=64 * 1024 * 1024,
        help="free-space safety margin, default 64 MiB",
    )
    parser.add_argument(
        "--rate",
        "--limit-rate",
        dest="limit_rate",
        type=byte_rate,
        default=0,
        help="shared payload bytes/sec, 0 unlimited",
    )
    parser.add_argument(
        "--deadline",
        type=duration,
        default=7200,
        help="cooperative whole-run seconds, default 7200",
    )
    parser.add_argument("-t", "--timeout", type=duration, default=30)
    parser.add_argument("-r", "--retries", type=int, default=2)
    parser.add_argument(
        "--token-file", help="private existing account token; otherwise GOFILE_TOKEN"
    )
    parser.add_argument(
        "--password-env", help="name of environment variable for a shared content password"
    )
    parser.add_argument(
        "--auth-mode", choices=("browser", "quickjs", "auto", "api"), default="auto"
    )
    parser.add_argument("--proxy")
    parser.add_argument("--refresh-links", action="store_true")
    parser.add_argument("--no-verify", action="store_true", help="explicit size-only verification")
    parser.add_argument(
        "--verify",
        dest="no_verify",
        action="store_false",
        default=argparse.SUPPRESS,
        help="enable hash verification (override a profile)",
    )
    parser.add_argument(
        "--continue-on-error",
        dest="fail_fast",
        action="store_false",
        default=argparse.SUPPRESS,
        help="continue after target failures (override a profile)",
    )
    parser.add_argument(
        "--forward",
        dest="reverse",
        action="store_false",
        default=argparse.SUPPRESS,
        help="use input order (override a profile)",
    )
    parser.add_argument("--include")
    parser.add_argument("--exclude")
    parser.add_argument("--min-size", type=byte_size, default=0)
    parser.add_argument("--max-size", type=byte_size)
    parser.add_argument(
        "--max-files", type=int, default=10_000_000, help="selection limit per link"
    )
    parser.add_argument("--format", choices=("auto", "json", "plain", "rich"), default="json")
    parser.add_argument(
        "--json", action="store_true", help="machine-readable JSON, overrides --format"
    )
    parser.add_argument("--no-color", action="store_true")
    parser.add_argument(
        "--offset", type=int, default=0, help="skip N unique targets before selection"
    )
    parser.add_argument("--take", type=int, help="process at most N unique targets after offset")
    parser.add_argument("--reverse", action="store_true", help="reverse selected target order")
    parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="cancel cooperatively after a target fails; parallel in-flight work may finish",
    )
    parser.add_argument(
        "--report", type=Path, help="create-only private JSON report; never overwrite"
    )
    from gofile_tool.cli.presentation import add_display_arguments

    add_display_arguments(parser)
    parser.usage = "gft check [LIST_FILE] [-p PROFILE] [OPTIONS]"
    groups = {
        "execution and budget": {
            "execute",
            "max_bytes",
            "unlimited",
            "jobs",
            "workers",
            "fail_fast",
        },
        "target selection": {
            "offset",
            "take",
            "reverse",
            "include",
            "exclude",
            "min_size",
            "max_size",
            "max_files",
        },
        "storage and verification": {
            "temp_root",
            "min_free_bytes",
            "lock_dir",
            "no_verify",
            "refresh_links",
        },
        "network and credentials": {
            "limit_rate",
            "deadline",
            "timeout",
            "retries",
            "token_file",
            "password_env",
            "auth_mode",
            "proxy",
        },
        "reports": {"format", "no_color", "report", "json"},
    }
    for title, destinations in groups.items():
        group = parser.add_argument_group(title)
        for action in parser._actions:
            if action.dest in destinations:
                parser._optionals._group_actions.remove(action)
                group._group_actions.append(action)
    parser.epilog = (
        str(parser.epilog)
        + " Profile: gft profile init; gft ck -p weekly -x. Units: 10GiB, 5MiB/s, 2h."
    )
    return parser


def _validate(args: argparse.Namespace) -> None:
    if (
        not 1 <= args.jobs <= MAX_JOBS
        or not 1 <= args.workers <= MAX_WORKERS
        or args.jobs * args.workers > MAX_COMBINED_WORKERS
    ):
        raise GofileError(
            "INVALID_INPUT",
            f"Use 1..{MAX_JOBS} jobs, 1..{MAX_WORKERS} workers, "
            f"and at most {MAX_COMBINED_WORKERS} combined workers",
        )
    if args.offset < 0 or (args.take is not None and args.take < 1):
        raise GofileError("INVALID_INPUT", "Offset must be nonnegative; take must be positive")
    if args.max_bytes is not None and args.max_bytes <= 0:
        raise GofileError("INVALID_INPUT", "--max-bytes must be positive")
    if args.min_free_bytes < 0 or not 0 <= args.retries <= 100:
        raise GofileError("INVALID_INPUT", "Invalid disk margin or retry limit")
    if not all(math.isfinite(v) and v > 0 for v in (args.timeout, args.deadline)):
        raise GofileError("INVALID_INPUT", "Timeout and deadline must be finite and positive")
    if not math.isfinite(args.limit_rate) or args.limit_rate < 0:
        raise GofileError("INVALID_INPUT", "Rate must be finite and non-negative")
    if args.temp_root is not None and (args.temp_root.is_symlink() or not args.temp_root.is_dir()):
        raise GofileError(
            "INVALID_INPUT", "Temporary parent must be an existing non-symlink directory"
        )
    from gofile_tool.transfers.planning import select_files

    select_files([], **selection_options(args))
    if args.execute and args.max_bytes is None and not args.unlimited:
        raise GofileError("INVALID_INPUT", "Execution requires --max-bytes or explicit --unlimited")


def _download_target(
    index: int,
    target: str,
    args: argparse.Namespace,
    root: Path,
    limiter: _PayloadLimiter,
    signal: _RunSignal,
    account: str,
    password: Optional[str],
) -> dict[str, Any]:
    if signal.is_set() or limiter.exhausted():
        return dict(
            index=index, target=target, ok=False, status="not_started", error_code="RUN_LIMIT"
        )
    from gofile_tool import Gofile

    result: dict[str, Any] = dict(
        index=index, target=target, ok=False, status="failed", retention_reset=None
    )
    try:
        # One client per target: never share mutable authentication sessions across callers.
        client = Gofile(
            token=account,
            proxy=args.proxy,
            auth_mode=args.auth_mode,
            timeout=args.timeout,
            retries=args.retries,
            deadline=max(0.001, signal.end - time.monotonic()),
            cancel_event=signal,
        )
        client.limiter = limiter
        with tempfile.TemporaryDirectory(prefix="target-", dir=root) as temporary:
            files = client.download(
                target,
                temporary,
                workers=args.workers,
                verify=not args.no_verify,
                password=password,
                refresh_links=args.refresh_links,
                **selection_options(args),
            )
            failed = sum(item.get("ok") is not True for item in files)
            # Only counts and codes survive cleanup; no direct links, raw errors or paths.
            codes = sorted(
                {
                    str(item.get("error", {}).get("code", "UNKNOWN"))
                    for item in files
                    if item.get("ok") is not True
                }
            )
            result.update(
                ok=bool(files) and not failed,
                status="downloaded" if files and not failed else "failed" if failed else "no_files",
                total_files=len(files),
                failed_files=failed,
                error_codes=codes,
            )
        result["temporary_payload_removed"] = True
    except (GofileError, OSError) as error:
        result["error_code"] = error.code if isinstance(error, GofileError) else "FILESYSTEM_ERROR"
    if args.fail_fast and not result["ok"]:
        signal.event.set()
    return result


def _execute(args: argparse.Namespace, targets: list[str]) -> dict[str, Any]:
    from gofile_tool.authentication.token_file import read_token_file

    account = (
        read_token_file(args.token_file) if args.token_file else os.environ.get("GOFILE_TOKEN")
    )
    if not account:
        raise GofileError("AUTH_REQUIRED", "Execution requires an existing account token")
    password = os.environ.get(args.password_env) if args.password_env else None
    if args.password_env and password is None:
        raise GofileError("INVALID_INPUT", "Password environment variable is not set")
    signal = _RunSignal(time.monotonic() + args.deadline)
    with SafeStore(args.lock_dir, {"name": "download-check-run"}):
        with tempfile.TemporaryDirectory(
            prefix="gft-download-check-", dir=args.temp_root
        ) as temporary:
            root = Path(temporary)
            limiter = _PayloadLimiter(args, root, signal)
            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                try:
                    results = list(
                        pool.map(
                            lambda pair: _download_target(
                                pair[0],
                                pair[1],
                                args,
                                root,
                                limiter,
                                signal,
                                account,
                                password,
                            ),
                            enumerate(targets, 1),
                        )
                    )
                except BaseException:
                    signal.event.set()
                    raise
            result = dict(
                jobs=results,
                failed=sum(not row["ok"] for row in results),
                admitted_payload_bytes=limiter.admitted,
                observed_payload_bytes=limiter.observed,
                deadline_reached=time.monotonic() >= signal.end,
                retention_reset=None,
            )
    result["temporary_payload_removed"] = True
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    envelope: dict[str, Any] = dict(
        schema_version="1", ok=False, command="check-downloads", data=None, error=None, warnings=[]
    )
    args = None
    code = 0
    try:
        args = _parser().parse_args(argv)
        _validate(args)
        targets = list(dict.fromkeys(normalize_code(t) for t in read_targets(args.list_file)))
        targets = targets[args.offset :][: args.take]
        if args.reverse:
            targets.reverse()
        if not targets:
            raise GofileError("INVALID_INPUT", "No targets selected")
        if args.report and os.path.lexists(args.report):
            raise GofileError("COLLISION", "Report exists; choose a new path")
        if not args.execute:
            envelope["data"] = dict(
                preview=True,
                targets=targets,
                jobs=args.jobs,
                workers=args.workers,
                max_bytes=args.max_bytes,
                unlimited=args.unlimited,
                metadata_inspected=False,
                network_access=False,
                retention_reset=None,
            )
        else:
            envelope["data"] = _execute(args, targets)
            if envelope["data"]["failed"]:
                raise GofileError(
                    "PARTIAL_FAILURE", "Some download checks failed or were not started"
                )
        envelope["ok"] = True
    except (GofileError, OSError) as error:
        code = error.exit_code if isinstance(error, GofileError) else 6
        envelope["error"] = GofileError(
            error.code if isinstance(error, GofileError) else "FILESYSTEM_ERROR",
            "Download check did not complete; inspect error code and per-target results",
        ).as_dict()
    except KeyboardInterrupt:
        code = 130
        envelope["error"] = GofileError(
            "CANCELLED",
            "Download check interrupted; inspect temporary storage after forced termination",
        ).as_dict()
    if args and args.report:
        import json

        try:
            fd = os.open(args.report, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(envelope, stream, ensure_ascii=True)
                stream.write("\n")
        except OSError:
            code = 6
            envelope.update(
                ok=False,
                error=GofileError(
                    "FILESYSTEM_ERROR",
                    "Could not create private report; existing files are never overwritten",
                ).as_dict(),
            )
    from gofile_tool.cli.presentation import display_options

    emit(
        envelope,
        output_mode(args) if args else "json",
        args.no_color if args else False,
        **display_options(args),
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
