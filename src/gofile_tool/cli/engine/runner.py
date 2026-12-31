"""Command execution, exception mapping, and the process entry point."""

import errno
import os
import tempfile
from argparse import Namespace
from collections.abc import Sequence
from typing import Any, Optional, cast

import requests

from gofile_tool import i18n
from gofile_tool.api.transport import network_failure_message
from gofile_tool.cli.commands import execute
from gofile_tool.cli.option_policy import reject_unused_options
from gofile_tool.cli.output import emit, empty_envelope, output_mode
from gofile_tool.cli.parser import ALIASES, build_parser, configure_deadline
from gofile_tool.client import Gofile
from gofile_tool.errors import GofileError

from .tokens import _cleanup_token_export, _open_token_export, _TokenExport, _transfer_password
from .validation import _validate_request_options, _validate_target


def _check_token_override(args: Namespace, token_override: Optional[str]) -> None:
    """Reject `--token-stdin` here and validate/conflict-check a worker-supplied token."""
    if args.token_stdin:
        raise GofileError(
            "INVALID_INPUT",
            "--token-stdin is handled by the installed gft supervisor; use the gft entrypoint",
        )
    if token_override is not None:
        if (
            args.cmd == "guest"
            or args.token_file
            or getattr(args, "token_pool", None)
            or getattr(args, "token_keyring", None)
            or os.environ.get("GOFILE_TOKEN")
        ):
            raise GofileError(
                "INVALID_INPUT", "Worker stdin credentials conflict with the selected token source"
            )
        if (
            not token_override
            or len(token_override) > 8192
            or any(ord(ch) < 33 or ord(ch) > 126 for ch in token_override)
        ):
            raise GofileError("INVALID_INPUT", "Invalid worker stdin credential")


def _apply_token_source(
    args: Namespace, token_override: Optional[str], kr_spec: Optional[str]
) -> None:
    """Resolve args.token from pool/file/keyring/override (single source, already checked)."""
    if getattr(args, "token_pool", None):
        from gofile_tool.authentication.token_pool import read_token_pool_file

        args.pool_tokens = read_token_pool_file(args.token_pool)
        args.token = args.pool_tokens[0]
    elif args.token_file:
        from gofile_tool.authentication.token_file import read_token_file

        args.token = read_token_file(args.token_file)
    elif kr_spec:
        from gofile_tool.authentication.keyring_store import get_keyring_secret

        spec = kr_spec if ":" in kr_spec else f"gofile-tool:{kr_spec}"
        args.token = get_keyring_secret(spec)
    elif token_override is not None:
        args.token = token_override


def _resolve_token(args: Namespace, token_override: Optional[str] = None) -> None:
    _check_token_override(args, token_override)
    args.token = None
    args.pool_tokens = None
    kr_spec = getattr(args, "token_keyring", None)
    if args.cmd == "guest" and (args.token_file or getattr(args, "token_pool", None) or kr_spec):
        raise GofileError("INVALID_INPUT", "guest creates a new account; do not pass a token file")
    sources = sum(bool(x) for x in (args.token_file, getattr(args, "token_pool", None), kr_spec))
    if sources > 1:
        raise GofileError(
            "INVALID_INPUT", "Use only one of --token-file, --token-pool, or --token-keyring"
        )
    _apply_token_source(args, token_override, kr_spec)
    if args.cmd == "login" and not (args.token or os.environ.get("GOFILE_TOKEN")):
        raise GofileError("AUTH_REQUIRED", "login requires an account token")


def _local_result(args: Namespace) -> Optional[dict[str, Any]]:
    """Return results for commands that need no credential resolution or network client."""
    if args.cmd == "completion":
        from gofile_tool.cli.completion import completion

        return {"shell": args.target, "script": completion(args.target)}
    from gofile_tool.cli.expansion_handlers import dispatch_local

    handled = dispatch_local(args)
    if handled is not None:
        return handled
    if args.local:
        from gofile_tool.diagnostics import export_report, fix_plan, local_report

        if args.diagnostic_file:
            report = export_report(
                args.diagnostic_file,
                output=args.out,
                proxy=args.proxy,
                sandbox=not args.browser_no_sandbox,
            )
        else:
            report = local_report(args.out, proxy=args.proxy, sandbox=not args.browser_no_sandbox)
        if getattr(args, "fix_plan", False):
            # The plan is derived from the same checks, so an exported report carries it too.
            report["fix_plan"] = fix_plan(report)
        return report
    return None


def _prepare_command(args: Namespace, envelope: dict[str, Any]) -> None:
    """Normalize command aliases, language, and deadline before preflight."""
    configure_deadline(args)
    i18n.set_language(args.lang or os.environ.get("GFT_LANG") or "en")
    args.cmd = ALIASES.get(args.cmd, args.cmd)
    envelope["command"] = args.cmd


def _map_exception(cause: Exception) -> GofileError:
    """Convert expected command failures to the established public error envelope."""
    if isinstance(cause, GofileError):
        return cause
    if isinstance(cause, FileExistsError):
        return GofileError(
            "COLLISION",
            "Destination already exists: " + str(cause.filename or cause),
        )
    if isinstance(cause, FileNotFoundError):
        return GofileError(
            "NOT_FOUND",
            "File or directory not found: " + str(cause.filename or cause),
        )
    if isinstance(cause, PermissionError):
        return GofileError(
            "FILESYSTEM_ERROR",
            "Permission denied: " + str(cause.filename or cause),
        )
    if isinstance(cause, NotADirectoryError):
        return GofileError(
            "FILESYSTEM_ERROR",
            "Path component is not a directory: " + str(cause.filename or cause),
        )
    if isinstance(cause, IsADirectoryError):
        return GofileError(
            "INVALID_INPUT",
            "Expected a file but found a directory: " + str(cause.filename or cause),
        )
    if isinstance(cause, requests.RequestException):
        # `requests` exceptions subclass OSError; a read timeout is a network failure,
        # never a filesystem one.
        return GofileError("NETWORK_ERROR", network_failure_message(cause), retryable=True)
    if isinstance(cause, OSError) and cause.errno == errno.EADDRINUSE:
        # A taken port reaches here from the local listeners (`serve`, `webui`). It is not a
        # filesystem failure and "check free space" would be the wrong advice, so name the cause
        # and the fix instead.
        return GofileError(
            "INVALID_INPUT",
            "Address already in use: another process holds that port; "
            "pass --port 0 for an ephemeral port or choose a free port",
        )
    if isinstance(cause, OSError):
        return GofileError(
            "FILESYSTEM_ERROR",
            "Filesystem operation failed: " + (cause.strerror or str(cause)),
        )
    if isinstance(cause, ValueError):
        return GofileError("INVALID_INPUT", "Invalid input: " + str(cause))
    return GofileError("INTERNAL_ERROR", "Unexpected internal error")


def _persist_token(args: Namespace, token: str, state: _TokenExport) -> None:
    """Persist a token completely before publishing its export file."""
    if args.force and state.fd is None:
        parent = os.path.dirname(os.path.abspath(args.export_token))
        state.fd, state.temp = tempfile.mkstemp(prefix=".gft-token-", dir=parent)
    os.lseek(cast(int, state.fd), 0, 0)
    os.ftruncate(cast(int, state.fd), 0)
    payload = (token + "\n").encode()
    while payload:
        written = os.write(cast(int, state.fd), payload)
        if written <= 0:
            raise OSError("Unable to write complete token")
        payload = payload[written:]
    os.fsync(cast(int, state.fd))
    if args.force:
        # Clear ownership before closing; never retry a close with ambiguous descriptor state.
        closing_fd, state.fd = state.fd, None
        os.close(cast(int, closing_fd))
        os.replace(cast(str, state.temp), args.export_token)
        state.temp = None
    state.persisted = True


def run(
    argv: Optional[Sequence[str]] = None, *, token_override: Optional[str] = None
) -> tuple[dict[str, Any], int, Optional[Namespace]]:
    """Parse `argv`, run one command, and return its envelope, exit code, and arguments."""
    client: Optional[Gofile] = None
    args: Optional[Namespace] = None
    token_export = _TokenExport()
    envelope = empty_envelope()
    exit_code = 0
    try:
        i18n.configure_from_argv(argv)
        parser = build_parser()
        args = parser.parse_args(argv)
        _prepare_command(args, envelope)
        _validate_request_options(args)
        # Specific range/scope checks keep their messages; the generic policy
        # then rejects anything else the command never reads.
        reject_unused_options(parser, argv, args.cmd)
        # Single guardrail choke point: applies gft.policy.toml before any command
        # runs, local or network (see gofile_tool.policy).
        from gofile_tool.policy import enforce_policy

        enforce_policy(args)
        local_data = _local_result(args)
        if local_data is not None:
            envelope.update(ok=True, data=local_data)
            return envelope, 0, args
        if args.cmd == "stop-tor":
            raise GofileError("INVALID_INPUT", "GFT does not manage external Tor processes")
        _validate_target(args)
        _resolve_token(args, token_override)
        password = _transfer_password(args)
        token_export.fd, token_export.temp = _open_token_export(args, envelope["warnings"])
        client_extra: dict[str, Any] = {}
        if getattr(args, "adaptive_rate", False):
            client_extra["adaptive_rate"] = True
        if getattr(args, "max_rps", 0):
            client_extra["max_rps"] = args.max_rps
        client = Gofile(
            token=args.token,
            limit_rate=args.limit_rate,
            proxy=args.proxy,
            timeout=args.timeout,
            retries=args.retries,
            deadline=args.deadline,
            auth_mode=args.auth_mode,
            browser_sandbox=not args.browser_no_sandbox,
            upload_region=args.upload_region,
            token_pool=getattr(args, "pool_tokens", None),
            retry_guest=getattr(args, "retry_guest", False),
            strict_names=getattr(args, "strict", False),
            **client_extra,
        )
        if args.cmd == "guest":
            # Treat guest as an explicit request, regardless of any existing environment token.
            client.token = None
        if args.browser_no_sandbox:
            envelope["warnings"].append(
                "Chromium sandbox explicitly disabled; use an isolated, unprivileged container"
            )
        # Persist credentials as soon as an account is minted, not only at shutdown:
        # a hard deadline can kill the worker before finally blocks run.
        if token_export.fd is not None:
            client.token_callback = lambda token: _persist_token(args, token, token_export)
            if client.token and args.cmd != "login":
                client.token_callback(client.token)
        data = execute(client, args, password, envelope)
        # Remote names that were skipped (never written) are surfaced once, centrally.
        envelope["warnings"].extend(client.warnings)
        if args.cmd in ("restore", "empty-recycle"):
            envelope["warnings"].append(
                "Upstream Gofile recycle/restore endpoint is experimental and may be unavailable"
            )
        if args.cmd == "reset-token":
            envelope["warnings"].append(
                "Account token invalidated immediately; the old token cannot be reused "
                "(guest accounts are unrecoverable — run `gft guest` for a new account)"
            )
        if args.cmd == "login":
            # Never save a rejected account token as a successful login.
            if not client.token or not client.token_callback:
                raise GofileError("INTERNAL_ERROR", "Login token could not be saved")
            client.token_callback(client.token)
        envelope.update(ok=True, data=data)
        wh_url = getattr(args, "webhook_url", None)
        if wh_url:
            from gofile_tool.jobs.webhooks import send_webhook

            wh_env = getattr(args, "webhook_secret_env", None)
            wh_secret = os.environ.get(wh_env) if wh_env else None
            if wh_env and not wh_secret:
                raise GofileError(
                    "INVALID_INPUT", f"--webhook-secret-env {wh_env} is not set in environment"
                )
            send_webhook(wh_url, f"gft.{args.cmd}.completed", envelope, signing_key=wh_secret)
    except KeyboardInterrupt:
        error = GofileError("CANCELLED", "Operation cancelled")
        envelope["error"] = error.as_dict()
        exit_code = error.exit_code
    except Exception as cause:
        error = _map_exception(cause)
        envelope["error"] = error.as_dict()
        exit_code = error.exit_code
    finally:
        close_fn = getattr(client, "close", None)
        if callable(close_fn):
            close_fn()
        exit_code = _cleanup_token_export(args, token_export, envelope, exit_code)
    return envelope, exit_code, args


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Expand profiles, run the command, print its envelope, and return the exit code."""
    import json
    import sys

    from gofile_tool.cli.profiles import dispatch, expand
    from gofile_tool.process_hardening import harden_process

    harden_process()

    try:
        expanded = expand(list(argv) if argv is not None else sys.argv[1:])
        routed = dispatch(expanded)
        if routed is not None:
            return routed
    except GofileError as failure:
        # Preserve the precise profile/expansion error and its stable exit code.
        envelope = empty_envelope()
        envelope["error"] = failure.as_dict()
        emit(envelope, "json", False)
        return failure.exit_code
    except OSError as cause:
        mapped = _map_exception(cause)
        envelope = empty_envelope()
        envelope["error"] = mapped.as_dict()
        emit(envelope, "json", False)
        return mapped.exit_code
    envelope, code, args = run(expanded)
    if (
        args is not None
        and args.cmd == "completion"
        and envelope["ok"]
        and not args.json
        and args.format != "json"
    ):
        sys.stdout.write(str(envelope["data"]["script"]))
        return code
    if args is not None and (
        (args.cmd == "stream-download" and args.out in (".", "-"))
        or (args.cmd == "git-lfs" and getattr(args, "lfs_mode", "config") == "transfer")
    ):
        if not envelope["ok"]:
            print(json.dumps(envelope, ensure_ascii=True), file=sys.stderr)
        return code
    from gofile_tool.cli.presentation import display_options

    emit(envelope, output_mode(args), getattr(args, "no_color", False), **display_options(args))
    return code
