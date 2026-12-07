"""Enforce hard CLI deadlines outside blocking DNS, socket, and browser operations."""

import json
import os
import signal
import subprocess  # nosec B404  # deadline and process-tree supervision require subprocess
import sys
import threading
from argparse import Namespace
from contextlib import contextmanager, nullcontext, suppress
from typing import Any, ContextManager, Iterator, NoReturn, Optional, Sequence, Union, cast

from gofile_tool import i18n
from gofile_tool.cli.output import emit, empty_envelope, output_mode, write_help
from gofile_tool.cli.parser import ALIASES, build_parser, configure_deadline, help_text_for_argv
from gofile_tool.errors import GofileError


def windows_taskkill_path() -> str:
    """Resolve taskkill from the OS system directory, never the current PATH."""
    import ctypes
    import ntpath

    # Access this Windows-only attribute with getattr because other platform stubs omit it.
    kernel32 = getattr(ctypes, "WinDLL")("kernel32", use_last_error=True)
    get_directory = kernel32.GetSystemDirectoryW
    get_directory.argtypes = [ctypes.POINTER(ctypes.c_wchar), ctypes.c_uint]
    get_directory.restype = ctypes.c_uint
    buffer = ctypes.create_unicode_buffer(32768)
    count = get_directory(buffer, len(buffer))
    if not count or count >= len(buffer) or not ntpath.isabs(buffer.value):
        raise OSError("Cannot determine Windows system directory")
    return ntpath.join(buffer.value, "taskkill.exe")


def terminate_tree(proc: subprocess.Popen[str]) -> None:
    if os.name == "posix":
        # Access POSIX-only attributes with getattr because Windows type stubs omit them.
        with suppress(ProcessLookupError):
            getattr(os, "killpg")(proc.pid, getattr(signal, "SIGKILL"))
    else:
        # Use taskkill /T to stop descendants, not unrelated Tor or browser services.
        try:
            subprocess.run(
                [windows_taskkill_path(), "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                shell=False,  # nosec B603  # system-directory taskkill and child PID only
                timeout=10,
            )
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.communicate()
        return
    proc.communicate()


def stderr_tail(stderr: Union[bytes, str, None], limit: int = 500) -> str:
    if not stderr:
        return ""
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", "replace")
    return stderr.strip()[-limit:]


@contextmanager
def termination_guard() -> Iterator[None]:
    """Convert POSIX SIGTERM to cancellation while supervising a worker.

    Signal handlers belong to the main thread. Library callers in other threads
    keep the process owner's signal policy; the CLI always runs in main.
    """
    if os.name != "posix" or threading.current_thread() is not threading.main_thread():
        yield
        return

    def interrupt(signum: int, frame: object) -> NoReturn:
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


def watch(
    command: Sequence[str],
    input_data: str,
    deadline: float,
    *,
    env: Optional[dict[str, str]] = None,
) -> tuple[str, str, int]:
    """Run a trusted command; pass untrusted data in input_data, never command.

    This helper does not sandbox an arbitrary executable. The CLI supplies a
    fixed worker command and sends its arguments over standard input.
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


def _read_token_stdin() -> str:
    """Read one bounded token line without putting the secret in argv or terminal echo."""
    if sys.stdin.isatty():
        raise GofileError("INVALID_INPUT", "--token-stdin requires piped or redirected stdin")
    raw = sys.stdin.readline(8195)
    if not raw or len(raw) > 8194 or (not raw.endswith("\n") and len(raw) > 8192):
        raise GofileError(
            "INVALID_INPUT", "Token stdin must contain one line of at most 8192 bytes"
        )
    token = raw.rstrip("\r\n")
    if not token or len(token) > 8192 or any(ord(ch) < 33 or ord(ch) > 126 for ch in token):
        raise GofileError("INVALID_INPUT", "Invalid token stdin content")
    return token


def _build_worker_request(
    args: Namespace, argv: Sequence[str], worker_env: dict[str, str]
) -> tuple[list[str], Optional[str]]:
    """Prepare worker arguments and route credentials through stdin only."""
    worker_argv = list(argv)
    worker_token = None
    if args.token_stdin:
        if args.cmd == "guest":
            raise GofileError(
                "INVALID_INPUT", "guest creates a new token; --token-stdin is not applicable"
            )
        if args.token_file or os.environ.get("GOFILE_TOKEN"):
            raise GofileError(
                "INVALID_INPUT", "Use only one of --token-stdin, --token-file, or GOFILE_TOKEN"
            )
        worker_token = _read_token_stdin()
        worker_argv = [item for item in worker_argv if item != "--token-stdin"]
    if (
        args.cmd == "login"
        and args.export_token
        and not args.target
        and not args.token_file
        and not worker_token
        and not worker_env.get("GOFILE_TOKEN")
    ):
        if not sys.stdin.isatty():
            raise GofileError(
                "AUTH_REQUIRED", "login needs a terminal or GOFILE_TOKEN/--token-file"
            )
        import getpass
        import warnings

        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                token = getpass.getpass(i18n.translate("Gofile account API token (hidden): "))
        except (getpass.GetPassWarning, EOFError):
            raise GofileError("AUTH_REQUIRED", "Unable to read a hidden token") from None
        if not token or any(ord(ch) < 33 or ord(ch) > 126 for ch in token):
            raise GofileError("INVALID_INPUT", "Invalid account token")
        # Keep the prompt token out of argv and environment; send it through worker stdin.
        worker_token = token
    return worker_argv, worker_token


def _process_worker_result(
    stdout: str, stderr: str, code: int, envelope: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    """Validate worker output and expose only a fixed stderr warning."""
    try:
        parsed = json.loads(stdout)
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict):
        envelope["error"] = GofileError(
            "WORKER_ERROR", "Worker exited without a valid result"
        ).as_dict()
        code = 6
    else:
        envelope = parsed
    tail = stderr_tail(stderr)
    if tail and code:
        envelope.setdefault("warnings", []).append(
            i18n.translate("Worker stderr omitted to prevent sensitive data exposure")
        )
    return envelope, code


def entrypoint() -> NoReturn:
    argv = sys.argv[1:]
    args = None
    envelope = empty_envelope()
    code = 0
    try:
        from gofile_tool.cli.profiles import dispatch, expand

        argv = expand(argv)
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
        if args.deadline <= 0:
            raise GofileError("INVALID_INPUT", "deadline must be positive")
        from math import isfinite

        if not isfinite(args.deadline):
            raise GofileError("INVALID_INPUT", "deadline must be finite")
        envelope["command"] = ALIASES.get(args.cmd, args.cmd)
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
        worker_env = os.environ.copy()
        worker_argv, worker_token = _build_worker_request(args, argv, worker_env)
        mode = output_mode(args)
        context: ContextManager[object] = nullcontext()
        if (
            mode == "rich"
            and sys.stderr.isatty()
            and not args.no_color
            and not os.environ.get("NO_COLOR")
        ):
            from rich.console import Console

            context = Console(stderr=True, no_color=False).status(
                "GFT · " + envelope["command"], spinner="dots"
            )
        worker_request: object = worker_argv
        if worker_token is not None:
            worker_request = {"argv": worker_argv, "token": worker_token}
        with context:
            stdout, stderr, code = watch(
                [sys.executable, "-m", "gofile_tool.cli.subprocess_worker"],
                json.dumps(worker_request),
                args.deadline,
                env=worker_env,
            )
        envelope, code = _process_worker_result(stdout, stderr, code, envelope)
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
    except OSError:
        envelope["error"] = GofileError("WORKER_ERROR", "Unable to start command worker").as_dict()
        code = 6
    from gofile_tool.cli.presentation import display_options

    emit(
        envelope,
        output_mode(args, argv),
        args.no_color if args is not None else ("--no-color" in argv),
        **display_options(args),
    )
    sys.exit(code)
