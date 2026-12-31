"""Help configuration for the repository, gateway, lifecycle, watch, and Git LFS commands."""

from typing import Optional

from .tables import _NETWORK_HELP_DESTS


def _configure_service_help(
    canonical: str, allowed: set[str], usage_args: list[str]
) -> tuple[bool, Optional[str]]:
    """Repository, gateway, lifecycle, watch, and Git LFS commands."""
    if canonical == "repo":
        usage_args.append("[SOURCE_OR_FOLDER_ID]")
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "repo_action",
                "folder_id",
                "snapshot_id",
                "tag",
                "prune",
                "yes",
                "out",
                "workers",
                "key_env",
                "sign_key_env",
                "verify_pubkey",
                "upload_region",
                "include",
                "exclude",
                "min_size",
                "max_size",
                "max_files",
            }
        )
        return True, "SOURCE_OR_FOLDER_ID"
    elif canonical == "serve":
        usage_args.append("CONTENT_ID")
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "protocol",
                "bind_host",
                "port",
                "bucket",
                "gateway_auth_env",
                "serve_requests",
                "bind_test",
                "mount",
                "rclone_arg",
                "dry_run",
                "password_env",
                "key_env",
                "identity_key_env",
            }
        )
        return True, "CONTENT_ID"
    elif canonical == "lifecycle":
        usage_args.append("FOLDER_OR_MIRROR_DIR")
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "lifecycle_action",
                "folder_id",
                "out",
                "warn_days",
                "extend_days",
                "workers",
                "hash_cache",
                "yes",
            }
        )
        return True, "FOLDER_OR_MIRROR_DIR"
    elif canonical == "watch":
        usage_args.extend(("LOCAL_DIR", "--folder-id FOLDER_ID"))
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "folder_id",
                "watch_interval",
                "max_cycles",
                "workers",
                "hash_cache",
                "include",
                "exclude",
                "min_size",
                "max_size",
                "max_files",
            }
        )
        return True, "LOCAL_DIR"
    elif canonical == "git-lfs":
        usage_args.append("[FOLDER_ID]")
        allowed.update(_NETWORK_HELP_DESTS | {"folder_id", "lfs_mode"})
        return True, "FOLDER_ID"
    return False, None
