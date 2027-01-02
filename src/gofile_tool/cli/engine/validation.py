"""Option validation for local, request, and target arguments."""

from argparse import Namespace

from gofile_tool.api.contents import validate_listing_options
from gofile_tool.api.management import validate_search_bounds
from gofile_tool.cli.extended_commands import NO_TARGET
from gofile_tool.errors import GofileError

_DRY_RUN_COMMANDS = ("upload", "download", "batch", "sync", "pack-heal")


def _dry_run_allowed(args: Namespace) -> bool:
    """`--dry-run` prints a transfer plan, or the rclone argv for `serve --mount`."""
    if args.cmd in _DRY_RUN_COMMANDS:
        return True
    return args.cmd == "serve" and bool(getattr(args, "mount", None))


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
                "doctor --local requires no target, credentials, network or token export",
            )


def _validate_request_options(args: Namespace) -> None:
    _validate_local_options(args)
    if getattr(args, "fix_plan", False) and not args.local:
        raise GofileError("INVALID_INPUT", "--fix-plan requires doctor --local")
    if args.dry_run and not _dry_run_allowed(args):
        raise GofileError(
            "INVALID_INPUT",
            "--dry-run requires upload, download, batch, sync, pack-heal, or serve --mount",
        )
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
    if (
        args.cmd not in NO_TARGET | {"doctor", "job-status", "guest", "login", "register"}
        and not args.target
    ):
        raise GofileError(
            "INVALID_INPUT",
            "A target is required",
            suggestion=(
                f"Pass the target for {args.cmd}: `gft {args.cmd} TARGET` — a content ID, "
                "a gofile.io/d/CODE link, or a local path where the command accepts one."
            ),
        )
    if args.cmd in ("guest", "login"):
        if args.target:
            raise GofileError("INVALID_INPUT", "guest and login do not accept a target")
        if not args.export_token:
            raise GofileError("INVALID_INPUT", "guest and login require --export-token FILE")
    if args.cmd == "register":
        if args.target:
            raise GofileError("INVALID_INPUT", "register does not accept a target")
        if not args.email:
            raise GofileError("INVALID_INPUT", "register requires --email ADDRESS")
        if (
            args.export_token
            or args.force
            or args.token_file
            or getattr(args, "token_pool", None)
            or getattr(args, "token_keyring", None)
        ):
            raise GofileError(
                "INVALID_INPUT",
                "register requests a sign-in link and does not use or export account credentials",
            )
