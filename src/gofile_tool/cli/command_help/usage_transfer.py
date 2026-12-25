"""Help configuration for the sync, pack, archive, and stream commands."""

from typing import Optional

from .tables import _NETWORK_HELP_DESTS


def _configure_transfer_help(
    canonical: str, allowed: set[str], usage_args: list[str]
) -> tuple[bool, Optional[str]]:
    """Sync, pack, archive, and stream transfer commands."""
    if canonical == "sync":
        usage_args.append("SOURCE_OR_CONTENT_ID")
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "out",
                "folder_id",
                "pull",
                "mirror",
                "bidirectional",
                "yes",
                "workers",
                "segments",
                "password_env",
                "include",
                "exclude",
                "min_size",
                "max_size",
                "max_files",
                "dry_run",
                "hash_cache",
            }
        )
        return True, "SOURCE_OR_CONTENT_ID"
    elif canonical == "pack-upload":
        usage_args.append("FILE")
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "folder_id",
                "chunk_size",
                "compression",
                "no_resume",
                "workers",
                "upload_region",
                "public",
                "export_token",
                "parity_shards",
                "sign_key_env",
            }
        )
        return True, "FILE"
    elif canonical == "pack-download":
        usage_args.append("CONTENT_ID")
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "out",
                "workers",
                "segments",
                "password_env",
                "limit_rate",
                "direct_unpack",
                "verify_pubkey",
            }
        )
        return True, "CONTENT_ID"
    elif canonical == "archive-upload":
        usage_args.append("DIRECTORY")
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "folder_id",
                "name",
                "key_env",
                "workers",
                "upload_region",
                "public",
                "export_token",
                "include",
                "exclude",
                "min_size",
                "max_size",
                "max_files",
                "archive_compression",
                "recipient_pubkey",
                "kdf",
            }
        )
        return True, "DIRECTORY"
    elif canonical == "archive-download":
        usage_args.append("CONTENT_ID")
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "out",
                "key_env",
                "identity_key_env",
                "password_env",
                "workers",
                "segments",
                "overwrite",
                "limit_rate",
            }
        )
        return True, "CONTENT_ID"
    elif canonical == "stream-upload":
        usage_args.append("--name FILENAME")
        allowed.update(
            _NETWORK_HELP_DESTS
            | {"name", "folder_id", "upload_region", "public", "export_token", "limit_rate"}
        )
        return True, None
    elif canonical == "stream-download":
        usage_args.append("CONTENT_ID")
        allowed.update(
            _NETWORK_HELP_DESTS | {"out", "file_name", "password_env", "no_verify", "limit_rate"}
        )
        return True, "CONTENT_ID"
    return False, None
