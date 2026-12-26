"""Validation, execution, and entry point of the temporary-download worker."""

import argparse
import math
import os
import tempfile
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

from gofile_tool.cli.extended_commands import read_targets, selection_options
from gofile_tool.cli.output import emit, output_mode
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.filesystem.store import SafeStore

from .common import MAX_COMBINED_WORKERS, MAX_JOBS, MAX_WORKERS
from .limiter import _PayloadLimiter, _RunSignal
from .parser import _parser


def _validate_bounds(args: argparse.Namespace) -> None:
    """Validate worker, offset, byte, margin, and retry bounds (first-error order)."""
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


def _validate_time_and_rate(args: argparse.Namespace) -> None:
    """Validate timeout, deadline, and rate-limit values."""
    if not all(math.isfinite(v) and v > 0 for v in (args.timeout, args.deadline)):
        raise GofileError("INVALID_INPUT", "Timeout and deadline must be finite and positive")
    if not math.isfinite(args.limit_rate) or args.limit_rate < 0:
        raise GofileError("INVALID_INPUT", "Rate must be finite and non-negative")


def _validate_paths_and_execution(args: argparse.Namespace) -> None:
    """Validate the temp parent, selection options, and execution budget requirement."""
    if args.temp_root is not None and (args.temp_root.is_symlink() or not args.temp_root.is_dir()):
        raise GofileError(
            "INVALID_INPUT", "Temporary parent must be an existing non-symlink directory"
        )
    from gofile_tool.transfers.planning import select_files

    select_files([], **selection_options(args))
    if args.execute and args.max_bytes is None and not args.unlimited:
        raise GofileError(
            "INVALID_INPUT",
            "Execution requires --max-bytes or explicit --unlimited",
            suggestion=(
                "Add -b/--max-bytes N to cap this run, or -U/--unlimited to accept downloads "
                "with no byte ceiling; the default check is an offline preview."
            ),
        )


def _validate(args: argparse.Namespace) -> None:
    _validate_bounds(args)
    _validate_time_and_rate(args)
    _validate_paths_and_execution(args)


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
        return {
            "index": index,
            "target": target,
            "ok": False,
            "status": "not_started",
            "error_code": "RUN_LIMIT",
        }
    from gofile_tool import Gofile

    result: dict[str, Any] = {
        "index": index,
        "target": target,
        "ok": False,
        "status": "failed",
        "retention_reset": None,
    }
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
            result = {
                "jobs": results,
                "failed": sum(not row["ok"] for row in results),
                "admitted_payload_bytes": limiter.admitted,
                "observed_payload_bytes": limiter.observed,
                "deadline_reached": time.monotonic() >= signal.end,
                "retention_reset": None,
            }
    result["temporary_payload_removed"] = True
    return result


def _sweep_stale_temp_dirs(args: argparse.Namespace, warnings: list[str]) -> None:
    """Remove age-gated leftovers of killed runs; a sweep failure never fails the command."""
    try:
        from gofile_tool.jobs.temp_downloads.cleanup import cleanup_temp_dirs

        result = cleanup_temp_dirs(target=args.temp_root, apply=True)
        removed = int(result["removed"])
    except (GofileError, OSError):
        return
    if removed:
        noun = "directory" if removed == 1 else "directories"
        warnings.append(
            f"Removed {removed} stale gft-download-check-* temp {noun} older than 24 h "
            "(left behind by a terminated run)"
        )


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the disposable download check, print its envelope, and return the exit code."""
    envelope: dict[str, Any] = {
        "schema_version": "1",
        "ok": False,
        "command": "check",
        "data": None,
        "error": None,
        "warnings": [],
    }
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
            envelope["data"] = {
                "preview": True,
                "targets": targets,
                "jobs": args.jobs,
                "workers": args.workers,
                "max_bytes": args.max_bytes,
                "unlimited": args.unlimited,
                "metadata_inspected": False,
                "network_access": False,
                "retention_reset": None,
            }
        else:
            _sweep_stale_temp_dirs(args, envelope["warnings"])
            envelope["data"] = _execute(args, targets)
            if envelope["data"]["failed"]:
                raise GofileError(
                    "PARTIAL_FAILURE", "Some download checks failed or were not started"
                )
        envelope["ok"] = True
    except (GofileError, OSError) as error:
        code = error.exit_code if isinstance(error, GofileError) else 6
        if isinstance(error, GofileError) and envelope["data"] is None:
            # No per-target results exist, so the curated reason replaces the pointer to results
            # that are absent. It describes the run itself, never a target's payload or link.
            envelope["error"] = error.as_dict()
        else:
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
