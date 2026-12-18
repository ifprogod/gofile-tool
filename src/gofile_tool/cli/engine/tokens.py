"""Token persistence, password transfer, and temporary token export files."""

import os
import tempfile
from argparse import Namespace
from dataclasses import dataclass
from typing import Any, Optional, Union, cast

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code


def save_token(path: Union[str, os.PathLike[str]], token: Optional[str]) -> None:
    """Write `token` to a new private file at `path`; never overwrite an existing file."""
    if not token:
        return
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(token + "\n")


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
        "pack-heal",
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
            try:
                token_fd = os.open(args.export_token, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                raise GofileError(
                    "COLLISION",
                    "Existing create-only --export-token target "
                    + str(args.export_token)
                    + " was not changed. Remove it, choose a different path, or pass --force to replace it.",
                ) from None
    return token_fd, token_temp


@dataclass
class _TokenExport:
    """Track token-export descriptors and atomic-replacement state."""

    fd: Optional[int] = None
    temp: Optional[str] = None
    persisted: bool = False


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
