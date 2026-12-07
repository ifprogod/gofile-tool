"""Run commands in process; use the installed entrypoint to add a process watchdog."""

import os
import tempfile
from argparse import Namespace
from dataclasses import dataclass
from typing import Any, Optional, Sequence, Union, cast

import requests

from gofile_tool import i18n
from gofile_tool.api.contents import validate_listing_options
from gofile_tool.api.management import validate_search_bounds
from gofile_tool.api.transport import network_failure_message
from gofile_tool.cli.commands import execute
from gofile_tool.cli.extended_commands import NO_TARGET
from gofile_tool.cli.option_policy import reject_unused_options
from gofile_tool.cli.output import emit, empty_envelope, output_mode
from gofile_tool.cli.parser import ALIASES, build_parser, configure_deadline
from gofile_tool.client import Gofile
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code


def save_token(path: Union[str, os.PathLike[str]], token: Optional[str]) -> None:
    if not token:
        return
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(token + "\n")


def _validate_local_options(args: Namespace) -> None:
    if args.local or args.diagnostic_file:
        if (
            args.cmd != "doctor"
            or not args.local
            or args.network_only
            or args.target
            or args.export_token
            or args.token_file
            or args.token_stdin
            or args.password_env
        ):
            raise GofileError(
                "INVALID_INPUT",
                "Local doctor requires no target, credentials, network or token export",
            )


def _validate_request_options(args: Namespace) -> None:
    _validate_local_options(args)
    if args.dry_run and args.cmd not in ("upload", "download", "batch", "sync"):
        raise GofileError("INVALID_INPUT", "--dry-run requires upload, download, batch, or sync")
    if args.network_strict and not args.network_only:
        raise GofileError("INVALID_INPUT", "--network-strict requires doctor --network-only")
    if args.network_only and (args.cmd != "doctor" or args.target or args.export_token):
        raise GofileError(
            "INVALID_INPUT", "--network-only requires doctor without a target or --export-token"
        )
    validate_search_bounds(args.cmd, args.created_after, args.created_before)
    validate_listing_options(
        args.cmd,
        page=args.page,
        page_size=args.page_size,
        sort_field=args.sort_field,
        sort_direction=args.sort_direction,
        content_filter=args.content_filter,
        max_depth=args.max_depth,
    )
    if (
        args.cmd not in ("upload", "pack-upload", "archive-upload", "stream-upload", "repo")
        and args.upload_region != "auto"
    ):
        raise GofileError(
            "INVALID_INPUT",
            "Upload region requires upload, pack-upload, archive-upload, stream-upload, or repo",
        )


def _validate_target(args: Namespace) -> None:
    if args.cmd not in NO_TARGET | {"doctor", "job-status", "guest", "login"} and not args.target:
        raise GofileError("INVALID_INPUT", "A target is required")
    if args.cmd in ("guest", "login"):
        if args.target:
            raise GofileError("INVALID_INPUT", "guest and login do not accept a target")
        if not args.export_token:
            raise GofileError("INVALID_INPUT", "guest and login require --export-token FILE")


def _resolve_token(args: Namespace, token_override: Optional[str] = None) -> None:
    if args.token_stdin:
        raise GofileError(
            "INVALID_INPUT",
            "--token-stdin is handled by the installed gft supervisor; use the gft entrypoint",
        )
    if token_override is not None:
        if args.cmd == "guest" or args.token_file or os.environ.get("GOFILE_TOKEN"):
            raise GofileError(
                "INVALID_INPUT", "Worker stdin credentials conflict with the selected token source"
            )
        if (
            not token_override
            or len(token_override) > 8192
            or any(ord(ch) < 33 or ord(ch) > 126 for ch in token_override)
        ):
            raise GofileError("INVALID_INPUT", "Invalid worker stdin credential")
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
    if args.cmd == "login" and not (args.token or os.environ.get("GOFILE_TOKEN")):
        raise GofileError("AUTH_REQUIRED", "login requires an account token")


def _transfer_password(args: Namespace) -> Optional[str]:
    if not 1 <= args.workers <= 1024:
        raise GofileError("INVALID_INPUT", "workers must be 1..1024")
    if not 1 <= getattr(args, "segments", 1) <= 128:
        raise GofileError("INVALID_INPUT", "segments must be 1..128")
    if not 1 <= getattr(args, "upload_workers", 1) <= 256:
        raise GofileError("INVALID_INPUT", "upload-workers must be 1..256")
    if getattr(args, "chunk_size", 64 * 1024 * 1024) < 1024 * 1024:
        raise GofileError("INVALID_INPUT", "chunk-size must be at least 1 MiB")
    if args.cmd in (
        "info",
        "download",
        "public",
        "pack-download",
        "pack-inspect",
        "archive-download",
        "archive-extract",
        "stream-download",
    ):
        normalize_code(args.target)
    if args.password_env and args.password_env not in os.environ:
        raise GofileError("INVALID_INPUT", "Password environment variable is not set")
    return os.environ.get(args.password_env) if args.password_env else None


def _open_token_export(args: Namespace, warnings: list[str]) -> tuple[Optional[int], Optional[str]]:
    token_fd = None
    token_temp = None
    if args.export_token and args.cmd == "upload" and args.dry_run:
        warnings.append(
            "--export-token is ignored with upload --dry-run; planning mints no credentials"
        )
    if args.export_token and not (args.cmd == "upload" and args.dry_run):
        if args.force:
            # Stage in the destination directory. Never truncate the old file
            # before a complete replacement token is safely persisted.
            if os.path.islink(args.export_token):
                raise GofileError("UNSAFE_PATH", "Token export must not be a symlink")
            if os.path.isdir(args.export_token):
                raise IsADirectoryError(21, "Is a directory", args.export_token)
            if os.path.lexists(args.export_token) and not os.path.isfile(args.export_token):
                raise GofileError("UNSAFE_PATH", "Token export must be a regular file")
            parent = os.path.dirname(os.path.abspath(args.export_token))
            token_fd, token_temp = tempfile.mkstemp(prefix=".gft-token-", dir=parent)
        else:
            token_fd = os.open(args.export_token, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    return token_fd, token_temp


def _local_result(args: Namespace) -> Optional[dict[str, Any]]:
    """Return results for commands that need no credential resolution or network client."""
    if args.cmd == "completion":
        from gofile_tool.cli.completion import completion

        return {"shell": args.target, "script": completion(args.target)}
    from gofile_tool.cli.roadmap_handlers import dispatch_local

    roadmap = dispatch_local(args)
    if roadmap is not None:
        return roadmap
    if args.local:
        from gofile_tool.diagnostics import export_report, local_report

        if args.diagnostic_file:
            return export_report(
                args.diagnostic_file,
                output=args.out,
                proxy=args.proxy,
                sandbox=not args.browser_no_sandbox,
            )
        return local_report(args.out, proxy=args.proxy, sandbox=not args.browser_no_sandbox)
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
            "Refusing to overwrite existing file: "
            + str(cause.filename or cause)
            + ". --export-token files are create-only; remove it, choose another path,"
            " or pass --force to overwrite",
        )
    if isinstance(cause, FileNotFoundError):
        return GofileError(
            "INVALID_INPUT",
            "File or directory not found: " + str(cause.filename or cause),
        )
    if isinstance(cause, PermissionError):
        return GofileError(
            "INVALID_INPUT",
            "Permission denied: " + str(cause.filename or cause),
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
    if isinstance(cause, OSError):
        return GofileError(
            "FILESYSTEM_ERROR",
            "Filesystem operation failed: " + (cause.strerror or str(cause)),
        )
    if isinstance(cause, ValueError):
        return GofileError("INVALID_INPUT", "Invalid input: " + str(cause))
    return GofileError("INTERNAL_ERROR", "Unexpected internal error")


@dataclass
class _TokenExport:
    """Track token-export descriptors and atomic-replacement state."""

    fd: Optional[int] = None
    temp: Optional[str] = None
    persisted: bool = False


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


def _cleanup_token_export(
    args: Optional[Namespace],
    state: _TokenExport,
    envelope: dict[str, Any],
    exit_code: int,
) -> int:
    """Close token-export resources and remove incomplete output without masking errors."""
    cleanup_path = state.temp
    if state.fd is not None:
        try:
            os.close(state.fd)
        except OSError:
            # A failed close has ambiguous descriptor state; do not retry it.
            if envelope["ok"]:
                close_error = GofileError(
                    "FILESYSTEM_ERROR",
                    "Token export close failed; command may already have completed",
                )
                envelope.update(ok=False, error=close_error.as_dict())
                exit_code = close_error.exit_code
            else:
                envelope["warnings"].append(
                    "Could not close token export file; inspect the export directory"
                )
        if not cast(Namespace, args).force and not state.persisted:
            cleanup_path = cast(Namespace, args).export_token
    if cleanup_path is not None:
        try:
            os.unlink(cleanup_path)
        except OSError:
            envelope["warnings"].append(
                "Could not remove an unused token export file; inspect the export directory"
            )
    return exit_code


def run(
    argv: Optional[Sequence[str]] = None, *, token_override: Optional[str] = None
) -> tuple[dict[str, Any], int, Optional[Namespace]]:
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
    import json
    import sys

    from gofile_tool.cli.profiles import dispatch, expand

    try:
        expanded = expand(list(argv) if argv is not None else sys.argv[1:])
        routed = dispatch(expanded)
        if routed is not None:
            return routed
    except (GofileError, OSError):
        envelope = empty_envelope()
        envelope["error"] = GofileError(
            "INVALID_INPUT", "Invalid CLI profile or configuration path"
        ).as_dict()
        emit(envelope, "json", False)
        return 2
    envelope, code, args = run(expanded)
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
