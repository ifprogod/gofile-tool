"""Short usage lines for the non-transfer commands; the group dispatchers live in the siblings."""

from typing import Optional

from .tables import _NETWORK_HELP_DESTS
from .usage_advanced import _configure_advanced_help
from .usage_service import _configure_service_help
from .usage_transfer import _configure_transfer_help


def _configure_content_help(
    canonical: str, allowed: set[str], usage_args: list[str]
) -> tuple[bool, Optional[str]]:
    """Visibility, deletion, verification, completion, and diagnostics commands."""
    if canonical == "public":
        usage_args.extend(("CONTENT_ID", "[--private]"))
        allowed.update(_NETWORK_HELP_DESTS | {"yes", "private"})
        return True, "CONTENT_ID"
    if canonical == "delete":
        usage_args.extend(("CONTENT_ID", "--yes"))
        allowed.update(_NETWORK_HELP_DESTS | {"yes"})
        return True, "CONTENT_ID"
    if canonical == "verify":
        usage_args.append("FILE")
        allowed.add("sha256")
    elif canonical == "completion":
        usage_args.append("SHELL")
    elif canonical == "env":
        usage_args.extend(("[--diff FILE]",))
        allowed.add("diff")
        return True, "TARGET"
    elif canonical == "support-bundle":
        usage_args.extend(("BUNDLE_DIR",))
        allowed.add("out")
        return True, "BUNDLE_DIR"
    elif canonical == "doctor":
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "local",
                "fix_plan",
                "diagnostic_file",
                "network_only",
                "network_strict",
                "out",
                "browser_no_sandbox",
            }
        )
    elif canonical in {"guest", "login"}:
        usage_args.append("--export-token FILE")
        allowed.update(_NETWORK_HELP_DESTS | {"export_token", "force", "browser_no_sandbox"})
        if canonical == "guest":
            allowed.difference_update({"token_file", "token_pool", "token_stdin"})
    elif canonical == "job-status":
        usage_args.extend(("--job-dir DIRECTORY", "[--summary]"))
        allowed.update({"job_dir", "summary"})
    elif canonical == "job-reconcile":
        usage_args.append("--job-dir DIRECTORY")
        allowed.update(_NETWORK_HELP_DESTS | {"job_dir", "apply"})
    elif canonical == "quota":
        allowed.update(_NETWORK_HELP_DESTS)
    elif canonical == "clean-locks":
        usage_args.extend(("[DIRECTORY]", "[--apply]"))
        allowed.add("apply")
        return True, "DIRECTORY"
    elif canonical == "history":
        usage_args.extend(
            (
                "[FILE]",
                "[--root DIRECTORY]",
                "[--size BYTES]",
                "[--sha256 HEX]",
                "[--md5 HEX]",
                "[--limit N]",
                "[--export FILE]",
            )
        )
        allowed.update({"root", "size", "sha256", "md5", "limit", "export"})
        return True, "FILE"
    elif canonical == "cleanup":
        usage_args.extend(
            (
                "[DIRECTORY]",
                "[--older-than DURATION]",
                "[--resume-older-than DURATION]",
                "[--apply]",
            )
        )
        allowed.update({"apply", "older_than", "resume_older_than"})
        return True, "DIRECTORY"
    elif canonical == "cache":
        usage_args.append("[stats|purge]")
        return True, "ACTION"
    return False, None


def _configure_crypto_help(
    canonical: str, allowed: set[str], usage_args: list[str]
) -> tuple[bool, Optional[str]]:
    """Encryption, duplicate audit, clone, pack inspection, and member extraction commands."""
    if canonical == "encrypt":
        usage_args.extend(
            ("INPUT_FILE", "-o OUTPUT_FILE", "[--key-env ENV_VAR | --recipient-pubkey HEX]")
        )
        allowed.update({"out", "key_env", "recipient_pubkey", "kdf", "encrypt_filenames"})
        return True, "INPUT_FILE"
    elif canonical == "decrypt":
        usage_args.extend(
            ("INPUT_FILE", "-o OUTPUT_FILE", "[--key-env ENV_VAR | --identity-key-env ENV_VAR]")
        )
        allowed.update({"out", "key_env", "identity_key_env"})
        return True, "INPUT_FILE"
    elif canonical == "dedup":
        usage_args.append("FOLDER_ID")
        allowed.update(
            _NETWORK_HELP_DESTS | {"recursive", "same_name", "apply", "yes", "against_cache"}
        )
        return True, "FOLDER_ID"
    elif canonical == "clone":
        usage_args.extend(("SOURCE_CODE_OR_ID", "--destination FOLDER_ID"))
        allowed.update(_NETWORK_HELP_DESTS | {"destination", "password_env"})
        return True, "SOURCE_CODE_OR_ID"
    elif canonical == "pack-inspect":
        usage_args.append("CONTENT_ID")
        allowed.update(_NETWORK_HELP_DESTS | {"password_env", "verify_pubkey"})
        return True, "CONTENT_ID"
    elif canonical == "pack-heal":
        usage_args.extend(("CONTENT_ID", "[--source local|parity]", "[--source-file FILE]"))
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "password_env",
                "verify_pubkey",
                "source",
                "source_file",
                "dry_run",
                "yes",
                "no_verify",
                "workers",
            }
        )
        return True, "CONTENT_ID"
    elif canonical == "archive-extract":
        usage_args.extend(("FOLDER_ID", "--member PATH"))
        allowed.update(_NETWORK_HELP_DESTS | {"member", "out", "password_env"})
        return True, "FOLDER_ID"
    return False, None


_SIMPLE_HELP_SECTIONS = (
    _configure_content_help,
    _configure_transfer_help,
    _configure_crypto_help,
    _configure_service_help,
    _configure_advanced_help,
)


def _configure_simple_help(
    canonical: str, allowed: set[str], usage_args: list[str]
) -> Optional[str]:
    """Configure help for single-purpose commands that need no network vocabulary."""
    for section in _SIMPLE_HELP_SECTIONS:
        handled, target = section(canonical, allowed, usage_args)
        if handled:
            return target
    return None
