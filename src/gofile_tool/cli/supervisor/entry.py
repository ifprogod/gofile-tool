"""Watch mode and the deadline-enforcing process entry point."""

import json
import os
import subprocess  # nosec B404  # deadline and process-tree supervision require subprocess
import sys
from argparse import Namespace
from collections.abc import Sequence
from contextlib import AbstractContextManager, nullcontext
from typing import Any, NoReturn, Optional, cast

from gofile_tool import i18n
from gofile_tool.cli import transfer_progress
from gofile_tool.cli.output import emit, empty_envelope, output_mode, write_help
from gofile_tool.cli.parser import ALIASES, build_parser, configure_deadline, help_text_for_argv
from gofile_tool.errors import GofileError

from .process import stderr_tail, terminate_tree, termination_guard
from .worker import _build_worker_request, _process_worker_result


def watch(
    command: Sequence[str],
    input_data: str,
    deadline: float,
    *,
    env: Optional[dict[str, str]] = None,
) -> tuple[str, str, int]:
    """Run a trusted command with untrusted data in `input_data`, never in `command`.

    This helper does not sandbox an arbitrary executable: the CLI supplies a fixed worker command
    and sends its arguments over standard input.
    """
    kw = (
        {"start_new_session": True}
        if os.name == "posix"
        # Access this Windows-only constant with getattr because other platform stubs omit it.
        else {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP")}
    )
    with termination_guard():
        proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            shell=False,  # nosec B603  # trusted worker command; external data uses stdin
            **kw,
        )
        try:
            stdout, stderr = proc.communicate(input_data, timeout=deadline)
            # Rely on communicate() to wait for termination and set returncode; keep the cast static only.
            return stdout, stderr or "", cast(int, proc.returncode)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            terminate_tree(proc)
            raise


def _validate_cli_deadline(args: Namespace) -> None:
    """Reject a non-positive or non-finite configured deadline."""
    if args.deadline <= 0:
        raise GofileError("INVALID_INPUT", "deadline must be positive")
    from math import isfinite

    if not isfinite(args.deadline):
        raise GofileError("INVALID_INPUT", "deadline must be finite")


def _supervise_worker(
    args: Namespace, argv: list[str], envelope: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    """Build the worker request, run it under the spinner context, and map its result."""
    worker_env = os.environ.copy()
    worker_argv, worker_token = _build_worker_request(args, argv, worker_env)
    mode = output_mode(args)
    context: AbstractContextManager[object] = nullcontext()
    stop_status: Any = None
    if (
        mode == "rich"
        and sys.stderr.isatty()
        and not args.no_color
        and not os.environ.get("NO_COLOR")
    ):
        from rich.console import Console

        status = Console(stderr=True, no_color=False).status(
            "GFT · " + envelope["command"], spinner="dots"
        )
        context = status
        # Handed to the progress bar: it stops this spinner the moment it
        # renders, so the spinner and the bar never fight over one line
        # (rich's Live.stop is idempotent, so a double stop is safe).
        stop_status = status.stop
    worker_request: object = worker_argv
    if worker_token is not None:
        worker_request = {"argv": worker_argv, "token": worker_token}
    try:
        # Rich TTY runs get a live progress bar fed by a side-channel file the
        # worker writes while stdout stays reserved for the event/envelope
        # contract (presentation only; no-op for plain/JSON/streamed runs).
        worker_env.update(transfer_progress.begin(args, on_start=stop_status))
        with context:
            stdout, stderr, code = watch(
                [sys.executable, "-m", "gofile_tool.cli.subprocess_worker"],
                json.dumps(worker_request),
                args.deadline,
                env=worker_env,
            )
    except OSError:
        raise GofileError("WORKER_ERROR", "Unable to start command worker") from None
    finally:
        transfer_progress.finish()
    return _process_worker_result(stdout, stderr, code, envelope)


def _known_command(argv: Sequence[str]) -> Optional[str]:
    """Return the canonical name of `argv[0]` when it names a command, else None."""
    if not argv or argv[0].startswith("-"):
        return None
    from gofile_tool.cli.catalog import GROUPS
    from gofile_tool.cli.vocabulary import FRONTEND_NAMES, frontend_command

    if argv[0] in FRONTEND_NAMES:
        return frontend_command(argv[0])
    name = ALIASES.get(argv[0], argv[0])
    names = {known for group in GROUPS.values() for known in group}
    return name if name in names else None


def entrypoint() -> NoReturn:
    """Supervise one `gft` invocation under its deadline and exit with its status."""
    argv = sys.argv[1:]
    args = None
    envelope = empty_envelope()
    code = 0
    try:
        from gofile_tool.cli.profiles import dispatch, expand

        # Configure the message language before profile expansion and early
        # dispatch so `--lang` / `GFT_LANG` also apply to their errors.
        i18n.configure_from_argv(argv)
        argv = expand(argv)
        from gofile_tool.cli.command_help import show_overview_if_bare

        overview = show_overview_if_bare(argv)
        if overview is not None:
            sys.exit(overview)
        # Name the command before any parser runs: a frontend parser rejects unknown
        # arguments with a fixed message, and an unnamed envelope cannot say which
        # command it came from.
        envelope["command"] = _known_command(argv)
        routed = dispatch(argv)
        if routed is not None:
            sys.exit(routed)
        i18n.configure_from_argv(argv)
        help_text = help_text_for_argv(argv)
        if help_text is not None:
            write_help(help_text, sys.stdout, no_color="--no-color" in argv)
            sys.stdout.flush()
            sys.exit(0)
        args = build_parser().parse_args(argv)
        configure_deadline(args)
        _validate_cli_deadline(args)
        envelope["command"] = ALIASES.get(args.cmd, args.cmd)
        if envelope["command"] == "completion":
            from gofile_tool.cli.engine import main as engine_main

            sys.exit(engine_main(argv))
        if envelope["command"] in (
            "stream-upload",
            "stream-download",
            "serve",
            "tui",
            "git-lfs",
        ) or (envelope["command"] == "batch" and args.target == "-"):
            if args.token_stdin:
                raise GofileError(
                    "INVALID_INPUT",
                    "--token-stdin cannot be combined with stdin/stdout streaming commands; use --token-file",
                )
            from gofile_tool.cli.engine import main as engine_main

            with termination_guard():
                sys.exit(engine_main(argv))
        envelope, code = _supervise_worker(args, argv, envelope)
    except GofileError as e:
        envelope["error"] = e.as_dict()
        code = e.exit_code
    except subprocess.TimeoutExpired as e:
        envelope["error"] = GofileError(
            "DEADLINE",
            "Hard CLI deadline reached; process-tree termination may be incomplete. Check exported"
            " credentials before retrying mutations.",
        ).as_dict()
        code = 4
        tail = stderr_tail(getattr(e, "stderr", None))
        if tail:
            envelope.setdefault("warnings", []).append(
                i18n.translate("Worker stderr omitted to prevent sensitive data exposure")
            )
    except KeyboardInterrupt:
        envelope["error"] = GofileError(
            "CANCELLED", "Cancelled; process-tree termination may be incomplete"
        ).as_dict()
        code = 130
    except OSError as cause:
        from gofile_tool.cli.engine.runner import _map_exception

        error = _map_exception(cause)
        envelope["error"] = error.as_dict()
        code = error.exit_code
    from gofile_tool.cli.presentation import display_options

    emit(
        envelope,
        output_mode(args, argv),
        args.no_color if args is not None else ("--no-color" in argv),
        **display_options(args),
    )
    sys.exit(code)
