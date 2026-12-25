"""Help configuration for the key, backup, control plane, envelope, signature, and TUI commands."""

from typing import Optional

from .tables import _NETWORK_HELP_DESTS


def _configure_advanced_help(
    canonical: str, allowed: set[str], usage_args: list[str]
) -> tuple[bool, Optional[str]]:
    """Key, backup, schedule, control plane, envelope, web UI, signature, and TUI commands."""
    if canonical == "keygen":
        usage_args.extend(("[--key-type x25519|ed25519]", "[-o KEY_FILE]", "[--audit]"))
        allowed.update({"key_type", "out", "force", "audit"})
        return True, None
    elif canonical == "backup-run":
        usage_args.append("JOB_SPEC")
        allowed.update(_NETWORK_HELP_DESTS | {"upload_region"})
        return True, "JOB_SPEC"
    elif canonical == "backup-drill":
        usage_args.extend(("JOB_SPEC", "-o WORK_DIRECTORY"))
        allowed.update(_NETWORK_HELP_DESTS | {"out", "upload_region"})
        return True, "JOB_SPEC"
    elif canonical == "schedule":
        usage_args.extend(("JOB_SPEC", "[--once|--max-cycles N]"))
        allowed.update(
            _NETWORK_HELP_DESTS | {"once", "max_cycles", "watch_interval", "upload_region"}
        )
        return True, "JOB_SPEC"
    elif canonical == "daemon":
        usage_args.extend(("run|status", "[--config-file FILE]", "[--once]"))
        allowed.update({"config_file", "once"})
        return True, "ACTION"
    elif canonical == "schedule-recipe":
        usage_args.extend(
            (
                "RECIPE",
                "[--platform systemd|launchd|windows]",
                "[--every DURATION | --at HH:MM]",
                "[--unit-name NAME]",
                "[--config-file FILE]",
            )
        )
        allowed.update(
            {
                "platform",
                "every",
                "at",
                "unit_name",
                "local_dir",
                "folder_id",
                "config_file",
            }
        )
        return True, "RECIPE"
    elif canonical == "plugin-list":
        return True, None
    elif canonical == "controlplane-user-add":
        usage_args.extend(("SUBJECT", "--role viewer|operator|admin", "--audit-log FILE"))
        allowed.update({"role", "audit_log"})
        return True, "SUBJECT"
    elif canonical == "audit-verify":
        usage_args.extend(("AUDIT_JSONL", "[--verify-pubkey HEX]", "[--strict]"))
        allowed.update({"verify_pubkey", "strict"})
        return True, "AUDIT_JSONL"
    elif canonical == "envelope-encrypt":
        usage_args.extend(
            (
                "INPUT_FILE",
                "-o OUTPUT_FILE",
                "[--key-env ENV | --passphrase-env ENV]",
                "[--recipient X25519_PUBLIC_HEX]",
            )
        )
        allowed.update({"out", "key_env", "passphrase_env", "recipient", "recipient_pubkey", "kdf"})
        return True, "INPUT_FILE"
    elif canonical == "envelope-decrypt":
        usage_args.extend(
            ("INPUT_FILE", "-o OUTPUT_FILE", "[--key-env ENV | --identity-key-env ENV]")
        )
        allowed.update({"out", "key_env", "identity_key_env"})
        return True, "INPUT_FILE"
    elif canonical == "webui":
        usage_args.append("[--root DIRECTORY]")
        allowed.update({"bind_host", "port", "allow_remote", "once", "root"})
        return True, None
    elif canonical == "sign":
        usage_args.extend(("MANIFEST_FILE", "--sign-key-env ENV_VAR", "[-o SIGNED_FILE]"))
        allowed.update({"sign_key_env", "out", "force"})
        return True, "MANIFEST_FILE"
    elif canonical == "verify-sig":
        usage_args.extend(("MANIFEST_FILE", "--verify-pubkey HEX"))
        allowed.update({"verify_pubkey"})
        return True, "MANIFEST_FILE"
    elif canonical == "tui":
        usage_args.append("[CONTENT_ID]")
        allowed.update(_NETWORK_HELP_DESTS | {"out", "password_env", "once"})
        return True, "CONTENT_ID"
    return False, None
