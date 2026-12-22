"""Subprocess worker request building and result handling."""

import json
import os
import sys
from argparse import Namespace
from collections.abc import Sequence
from typing import Any, Optional

from gofile_tool import i18n
from gofile_tool.errors import GofileError

from .process import stderr_tail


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
    worker_argv, worker_token = _apply_token_stdin(args, list(argv), None)
    worker_token = _prompt_login_token(args, worker_token, worker_env) or worker_token
    return worker_argv, worker_token


def _apply_token_stdin(
    args: Namespace, worker_argv: list[str], worker_token: Optional[str]
) -> tuple[list[str], Optional[str]]:
    """Consume `--token-stdin` (conflict-checked) and strip it from the worker argv."""
    if args.token_stdin:
        if args.cmd == "guest":
            raise GofileError(
                "INVALID_INPUT", "guest creates a new token; --token-stdin is not applicable"
            )
        if (
            args.token_file
            or getattr(args, "token_pool", None)
            or getattr(args, "token_keyring", None)
            or os.environ.get("GOFILE_TOKEN")
        ):
            raise GofileError(
                "INVALID_INPUT",
                "Use only one of --token-stdin, --token-file, --token-pool, "
                "--token-keyring, or GOFILE_TOKEN",
            )
        worker_token = _read_token_stdin()
        worker_argv = [item for item in worker_argv if item != "--token-stdin"]
    return worker_argv, worker_token


def _prompt_login_token(
    args: Namespace, worker_token: Optional[str], worker_env: dict[str, str]
) -> Optional[str]:
    """Prompt for a hidden login token when no credential source is configured."""
    if (
        args.cmd == "login"
        and args.export_token
        and not args.target
        and not args.token_file
        and not getattr(args, "token_pool", None)
        and not getattr(args, "token_keyring", None)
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
        return token
    return None


def _process_worker_result(
    stdout: str, stderr: str, code: int, envelope: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    """Validate worker output, re-emit streamed events, expose only a fixed stderr warning.

    With ``--stream-json`` the worker prints JSON Lines progress events before
    its final envelope; parsing the whole buffer as one JSON object would turn
    a successful run into WORKER_ERROR. Progress events always carry an
    ``event`` key (see `stream_events.emit_event`) while the engine envelope
    carries ``ok``/``data``/``error`` — the last envelope-shaped object is the
    result, every other object is re-emitted for the CLI consumer. A trailing
    progress event from a crashed run must never be mistaken for the result.
    """
    objects: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed_line = json.loads(stripped)
        except ValueError:
            continue
        if isinstance(parsed_line, dict):
            objects.append(parsed_line)
    envelope_idx: Optional[int] = None
    for idx, obj in enumerate(objects):
        if "event" not in obj:
            envelope_idx = idx
    parsed: object = objects[envelope_idx] if envelope_idx is not None else None
    for idx, event in enumerate(objects):
        if idx != envelope_idx:
            print(json.dumps(event, ensure_ascii=True, default=str), flush=True)
    if not isinstance(parsed, dict):
        envelope["error"] = GofileError(
            "WORKER_ERROR", "Worker exited without a valid result"
        ).as_dict()
        code = 6
    else:
        envelope = parsed
    # Surface fixed provider notices (e.g. the auto→browser token fallback) on the
    # user's stderr; this runs after the rich spinner stopped, so no line fights.
    for line in stderr.splitlines():
        if line.startswith("gft-notice:"):
            print(line, file=sys.stderr, flush=True)
    tail = stderr_tail(stderr)
    if tail and code:
        envelope.setdefault("warnings", []).append(
            i18n.translate("Worker stderr omitted to prevent sensitive data exposure")
        )
    return envelope, code
