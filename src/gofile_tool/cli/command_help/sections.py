"""Per-command help configuration for transfer, list, and management commands."""

from typing import Optional

from gofile_tool.api.management import OPERATIONS
from gofile_tool.cli.stream_events import LONG_COMMANDS

from .tables import _NETWORK_HELP_DESTS
from .usage import _configure_simple_help


def _configure_transfer_help(canonical: str, allowed: set[str], usage_args: list[str]) -> str:
    """Configure help for info, download, and upload commands."""
    if canonical == "info":
        target_name = "CONTENT_ID"
        usage_args.append(target_name)
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "password_env",
                "page",
                "page_size",
                "sort_field",
                "sort_direction",
                "content_filter",
                "max_depth",
            }
        )
    elif canonical == "download":
        target_name = "CONTENT_ID"
        usage_args.append(target_name)
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "password_env",
                "out",
                "workers",
                "segments",
                "resume_segments",
                "adaptive_schedule",
                "region_probe",
                "no_verify",
                "limit_rate",
                "refresh_links",
                "include",
                "exclude",
                "min_size",
                "max_size",
                "max_files",
                "dry_run",
                "use_cache",
                "cache_size",
            }
        )
    else:
        target_name = "FILE_OR_DIRECTORY"
        usage_args.append(target_name)
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "out",
                "workers",
                "upload_workers",
                "limit_rate",
                "job_dir",
                "resume",
                "reconcile",
                "journal_backend",
                "folder_id",
                "upload_region",
                "public",
                "replace",
                "include",
                "exclude",
                "min_size",
                "max_size",
                "max_files",
                "dry_run",
                "recursive",
                "export_token",
                "force",
                "sign_plan",
                "plan_token",
                "stream_json",
                "verify_sample",
                "verify_sample_seed",
                "idempotency_key",
            }
        )
    return target_name


def _configure_list_help(canonical: str, allowed: set[str], usage_args: list[str]) -> str:
    """Configure help for recursive listings and batch downloads."""
    if canonical in {"tree", "links"}:
        target_name = "CONTENT_ID"
        usage_args.append(target_name)
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "password_env",
                "include",
                "exclude",
                "min_size",
                "max_size",
                "max_files",
            }
        )
        return target_name
    target_name = "LIST_FILE"
    usage_args.append(target_name)
    allowed.update(
        _NETWORK_HELP_DESTS
        | {
            "password_env",
            "out",
            "workers",
            "segments",
            "resume_segments",
            "no_verify",
            "limit_rate",
            "refresh_links",
            "include",
            "exclude",
            "min_size",
            "max_size",
            "max_files",
            "dry_run",
        }
    )
    return target_name


def _configure_management_help(
    canonical: str, allowed: set[str], usage_args: list[str]
) -> Optional[str]:
    """Configure required arguments and options for owner-scoped operations."""
    _, _, required = OPERATIONS[canonical]
    allowed.update(_NETWORK_HELP_DESTS)
    if canonical == "register":
        allowed.add("email")
        usage_args.append("--email ADDRESS")
        return None
    if canonical in {"mkdir", "rename", "set", "direct-link", "update-link"}:
        allowed.update({"value", "value_file"})
    if canonical == "set":
        allowed.update({"attribute", "delete_after_expiry"})
    if canonical in {"copy", "move"}:
        allowed.add("destination")
    if canonical in {"update-link", "delete-link"}:
        allowed.add("link_id")
    if canonical == "search":
        allowed.update({"query", "created_after", "created_before"})
    if canonical in {"copy", "import", "search"}:
        allowed.add("password_env")
    if canonical in {"set", "rename"}:
        allowed.add("recursive")
    if canonical in {"delete-link", "empty-recycle", "set", "reset-token"}:
        allowed.add("yes")
    target_name = None
    if "target" in required:
        target_name = "PARENT_ID" if canonical == "mkdir" else "CONTENT_ID_OR_FOLDER_ID"
        usage_args.append(target_name)
    if "destination" in required:
        usage_args.append("--destination FOLDER_ID")
    if "attribute" in required:
        usage_args.append("--attribute ATTRIBUTE")
    if "value" in required:
        usage_args.append("--value JSON | --value-file FILE")
    if "link_id" in required:
        usage_args.append("--link-id LINK_ID")
    if "query" in required:
        usage_args.append("--query TEXT")
    if canonical in {"delete-link", "empty-recycle", "reset-token"}:
        usage_args.append("--yes")
    elif canonical != "set":
        # `set --attribute expiry` is destructive and keeps --yes.
        allowed.discard("yes")
    return target_name


def _configure_command_help(
    canonical: str, allowed: set[str], usage_args: list[str]
) -> Optional[str]:
    """Choose the argument vocabulary for one canonical command."""
    target: Optional[str]
    if canonical in {"info", "download", "upload"}:
        target = _configure_transfer_help(canonical, allowed, usage_args)
    elif canonical in {"tree", "links", "batch"}:
        target = _configure_list_help(canonical, allowed, usage_args)
    elif canonical in OPERATIONS:
        target = _configure_management_help(canonical, allowed, usage_args)
    else:
        target = _configure_simple_help(canonical, allowed, usage_args)
    if canonical in LONG_COMMANDS:
        # Long runs stream command_start/item_done/command_done, so the flag is part of
        # this command's vocabulary instead of a transfer-only option.
        allowed.add("stream_json")
        usage_args.append("[--stream-json]")
    return target
