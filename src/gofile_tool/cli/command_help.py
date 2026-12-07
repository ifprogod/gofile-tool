"""Render focused, command-specific help from the shared parser vocabulary."""

import argparse
from typing import Optional

from gofile_tool.api.management import OPERATIONS
from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED_COMMANDS
from gofile_tool.cli.extended_commands import NO_TARGET
from gofile_tool.errors import GofileError

_HELP_DESCRIPTIONS = {
    "info": "Read content metadata. A 401 response is not proof that a content ID exists.",
    "download": "Download accessible files without overwriting existing destinations.",
    "upload": (
        "Upload one file or explicitly plan/run a recursive upload job. Guest uploads require "
        "--export-token FILE; recursive uploads require --folder-id and --job-dir."
    ),
    "public": "Make content you own public, or private again with --private.",
    "delete": "Delete content you own; confirmation is required.",
    "doctor": "Inspect local configuration, browser readiness or fixed network endpoints.",
    "completion": "Generate shell completion without contacting Gofile.",
    "stop-tor": "Removed compatibility command; GFT does not manage Tor processes.",
    "job-status": "Inspect a local upload/download job journal.",
    "guest": "Create a guest account and save its token to a private file.",
    "login": "Verify an existing account token and save it to a private file.",
    "tree": "List files recursively without downloading payloads.",
    "links": "List direct links; treat returned URLs as credentials.",
    "batch": "Download a bounded list of content IDs from a UTF-8 file.",
    "verify": "Calculate SHA-256 for a local file.",
    "schema": "Print the versioned JSON response schema.",
    "account": "Read account details using an owner token.",
    "servers": "List service servers; no owner token is required.",
    "mkdir": "Create a folder under a folder you own.",
    "rename": "Rename content you own.",
    "set": "Change a supported attribute on content you own.",
    "copy": "Copy content to an owned destination folder.",
    "move": "Move content to an owned destination folder.",
    "import": "Import content using owner permissions.",
    "search": "Search within a folder using owner permissions.",
    "direct-link": "Create a direct link for content you own.",
    "update-link": "Update an existing direct link.",
    "delete-link": "Delete an existing direct link; confirmation is required.",
    "restore": "Restore content from the recycle bin.",
    "empty-recycle": "Empty the recycle bin; this operation is destructive.",
    "quota": "Inspect storage usage and sliding 30-day ipTraffic usage.",
    "job-reconcile": "Reconcile uncertain inflight upload records against remote metadata.",
    "clean-locks": "Remove idle GFT lockfiles from runtime lock dir and optional target directory.",
    "sync": "Incrementally push, --pull, --mirror, or --bidirectional sync by MD5/size diff.",
    "pack-upload": "Split a large file into zero-disk verified chunks and upload with .gftpack.json.",
    "pack-download": "Download and reassemble a .gftpack folder with full-file SHA-256 verification.",
    "archive-upload": "Pack a directory into deterministic .tar.gz (optional GFTENC01) and upload.",
    "archive-download": "Download a remote .tar.gz/.gftenc archive and safely extract via SafeTarExtractor.",
    "stream-upload": "Stream stdin directly to Gofile with zero disk staging and MD5 verification.",
    "stream-download": "Stream a remote Gofile file directly to stdout with MD5 verification.",
    "encrypt": "Stream-encrypt a local file with GFTENC01 (AES-256-GCM + PBKDF2-SHA256).",
    "decrypt": "Stream-decrypt and authenticate a GFTENC01 encrypted file.",
    "dedup": "Audit or prune duplicate files in an owned folder by (size, MD5).",
    "clone": "Server-side cloud copy of a public share code/URL or UUID into an owned folder.",
    "pack-inspect": "Inspect a remote .gftpack manifest and optional Ed25519 signature without downloading parts.",
    "archive-extract": "Extract a single member from a seekable remote .tar.zst + .gftidx archive via HTTP Range; the target is the folder holding the archive and its index.",
    "repo": "Manage FastCDC content-defined deduplicated backup snapshots (init, backup, snapshots, restore, check).",
    "serve": "Run a local HTTP 206 Range, WebDAV, or S3-compatible gateway over Gofile content.",
    "lifecycle": "Audit expiring content, extend keepalive windows, or heal drift from a local mirror.",
    "watch": "Watch a local directory and incrementally push changes to an owned Gofile folder.",
    "git-lfs": "Generate Git LFS standalone agent config or run the JSONL custom transfer agent.",
    "keygen": "Generate an X25519 encryption keypair or Ed25519 manifest-signing keypair; -o saves a JSON object (algorithm, public_key, private_key), not raw hex.",
    "sign": "Sign a JSON manifest with an Ed25519 private key (in place, or to -o with --force to replace).",
    "verify-sig": "Verify an Ed25519-signed JSON manifest against a trusted public key.",
    "tui": "Open the dual-pane Rich terminal explorer and quota dashboard.",
    "backup-run": "Run a declarative JSON/TOML backup job against an owned Gofile folder.",
    "backup-drill": "Restore the latest backup into an isolated directory and compare every file.",
    "schedule": "Run a declarative backup job on its interval, once or for bounded cycles.",
    "plugin-list": "List built-in storage plugins and the semver plugin API version.",
    "controlplane-user-add": "Create an RBAC principal and print its one-time token.",
    "audit-verify": "Verify the hash chain of a control-plane audit JSONL file.",
    "envelope-encrypt": "Encrypt one file for multiple passphrases/X25519 recipients (GFTENC03).",
    "envelope-decrypt": "Decrypt a GFTENC03 envelope using a passphrase or X25519 private key.",
    "webui": "Run the local read-only web console with a per-process access token.",
}

_BASE_HELP_DESTS = {"json", "format", "no_color", "lang", "webhook_url", "webhook_secret_env"}
_PRESENTATION_DESTS = {"theme", "width", "rows", "compact"}
# Credential, routing and limit options are engine-level: every command accepts them.
_CREDENTIAL_DESTS = {
    "token_file",
    "token_pool",
    "token_keyring",
    "token_stdin",
    "proxy",
    "auth_mode",
    "password_env",
    "export_token",
    "force",
    "browser_no_sandbox",
    "no_tor",
}
_LIMIT_DESTS = {"timeout", "deadline", "retries", "retry_guest", "adaptive_rate"}
GLOBAL_OPTION_DESTS = _BASE_HELP_DESTS | _PRESENTATION_DESTS | _CREDENTIAL_DESTS | _LIMIT_DESTS
# The subset of global options listed in the focused help of network commands.
_NETWORK_HELP_DESTS = {
    "token_file",
    "token_pool",
    "token_keyring",
    "token_stdin",
    "proxy",
    "auth_mode",
    "timeout",
    "deadline",
    "retries",
    "retry_guest",
    "adaptive_rate",
}
_NETWORK_MARKERS = {"proxy", "auth_mode", "deadline"}
_TRANSFER_HELP_DESTS = {
    "out",
    "workers",
    "no_verify",
    "limit_rate",
    "job_dir",
    "resume",
    "refresh_links",
    "folder_id",
    "upload_region",
    "public",
    "yes",
    "include",
    "exclude",
    "min_size",
    "max_size",
    "max_files",
    "dry_run",
    "recursive",
}
_MANAGEMENT_HELP_DESTS = {
    "destination",
    "attribute",
    "value",
    "value_file",
    "link_id",
    "query",
    "page",
    "page_size",
    "sort_field",
    "sort_direction",
    "content_filter",
    "max_depth",
    "created_after",
    "created_before",
    "recursive",
    "yes",
}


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
                "include",
                "exclude",
                "min_size",
                "max_size",
                "max_files",
                "dry_run",
                "recursive",
                "export_token",
                "force",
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


def _configure_simple_help(
    canonical: str, allowed: set[str], usage_args: list[str]
) -> Optional[str]:
    """Configure help for single-purpose commands that need no network vocabulary."""
    if canonical == "public":
        usage_args.extend(("CONTENT_ID", "[--private]"))
        allowed.update(_NETWORK_HELP_DESTS | {"yes", "private"})
        return "CONTENT_ID"
    if canonical == "delete":
        usage_args.extend(("CONTENT_ID", "--yes"))
        allowed.update(_NETWORK_HELP_DESTS | {"yes"})
        return "CONTENT_ID"
    if canonical == "verify":
        usage_args.append("FILE")
        allowed.add("sha256")
    elif canonical == "completion":
        usage_args.append("SHELL")
    elif canonical == "doctor":
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "local",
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
        usage_args.append("--job-dir DIRECTORY")
        allowed.add("job_dir")
    elif canonical == "job-reconcile":
        usage_args.append("--job-dir DIRECTORY")
        allowed.update(_NETWORK_HELP_DESTS | {"job_dir", "apply"})
    elif canonical == "quota":
        allowed.update(_NETWORK_HELP_DESTS)
    elif canonical == "clean-locks":
        usage_args.append("[DIRECTORY]")
        return "DIRECTORY"
    elif canonical == "sync":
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
        return "SOURCE_OR_CONTENT_ID"
    elif canonical == "pack-upload":
        usage_args.append("FILE")
        allowed.update(
            _NETWORK_HELP_DESTS
            | {
                "folder_id",
                "chunk_size",
                "workers",
                "upload_region",
                "public",
                "export_token",
                "parity_shards",
                "sign_key_env",
            }
        )
        return "FILE"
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
        return "CONTENT_ID"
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
        return "DIRECTORY"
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
        return "CONTENT_ID"
    elif canonical == "stream-upload":
        usage_args.append("--name FILENAME")
        allowed.update(
            _NETWORK_HELP_DESTS
            | {"name", "folder_id", "upload_region", "public", "export_token", "limit_rate"}
        )
        return None
    elif canonical == "stream-download":
        usage_args.append("CONTENT_ID")
        allowed.update(
            _NETWORK_HELP_DESTS | {"out", "file_name", "password_env", "no_verify", "limit_rate"}
        )
        return "CONTENT_ID"
    elif canonical == "encrypt":
        usage_args.extend(
            ("INPUT_FILE", "-o OUTPUT_FILE", "[--key-env ENV_VAR | --recipient-pubkey HEX]")
        )
        allowed.update({"out", "key_env", "recipient_pubkey", "kdf", "encrypt_filenames"})
        return "INPUT_FILE"
    elif canonical == "decrypt":
        usage_args.extend(
            ("INPUT_FILE", "-o OUTPUT_FILE", "[--key-env ENV_VAR | --identity-key-env ENV_VAR]")
        )
        allowed.update({"out", "key_env", "identity_key_env"})
        return "INPUT_FILE"
    elif canonical == "dedup":
        usage_args.append("FOLDER_ID")
        allowed.update(_NETWORK_HELP_DESTS | {"recursive", "same_name", "apply", "yes"})
        return "FOLDER_ID"
    elif canonical == "clone":
        usage_args.extend(("SOURCE_CODE_OR_ID", "--destination FOLDER_ID"))
        allowed.update(_NETWORK_HELP_DESTS | {"destination", "password_env"})
        return "SOURCE_CODE_OR_ID"
    elif canonical == "pack-inspect":
        usage_args.append("CONTENT_ID")
        allowed.update(_NETWORK_HELP_DESTS | {"password_env", "verify_pubkey"})
        return "CONTENT_ID"
    elif canonical == "archive-extract":
        usage_args.extend(("FOLDER_ID", "--member PATH"))
        allowed.update(_NETWORK_HELP_DESTS | {"member", "out", "password_env"})
        return "FOLDER_ID"
    elif canonical == "repo":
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
        return "SOURCE_OR_FOLDER_ID"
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
                "password_env",
                "key_env",
                "identity_key_env",
            }
        )
        return "CONTENT_ID"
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
        return "FOLDER_OR_MIRROR_DIR"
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
        return "LOCAL_DIR"
    elif canonical == "git-lfs":
        usage_args.append("[FOLDER_ID]")
        allowed.update(_NETWORK_HELP_DESTS | {"folder_id", "lfs_mode"})
        return "FOLDER_ID"
    elif canonical == "keygen":
        usage_args.extend(("[--key-type x25519|ed25519]", "[-o KEY_FILE]"))
        allowed.update({"key_type", "out", "force"})
        return None
    elif canonical == "backup-run":
        usage_args.append("JOB_SPEC")
        allowed.update(_NETWORK_HELP_DESTS | {"upload_region"})
        return "JOB_SPEC"
    elif canonical == "backup-drill":
        usage_args.extend(("JOB_SPEC", "-o WORK_DIRECTORY"))
        allowed.update(_NETWORK_HELP_DESTS | {"out", "upload_region"})
        return "JOB_SPEC"
    elif canonical == "schedule":
        usage_args.extend(("JOB_SPEC", "[--once|--max-cycles N]"))
        allowed.update(
            _NETWORK_HELP_DESTS | {"once", "max_cycles", "watch_interval", "upload_region"}
        )
        return "JOB_SPEC"
    elif canonical == "plugin-list":
        return None
    elif canonical == "controlplane-user-add":
        usage_args.extend(("SUBJECT", "--role viewer|operator|admin", "--audit-log FILE"))
        allowed.update({"role", "audit_log"})
        return "SUBJECT"
    elif canonical == "audit-verify":
        usage_args.append("AUDIT_JSONL")
        return "AUDIT_JSONL"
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
        return "INPUT_FILE"
    elif canonical == "envelope-decrypt":
        usage_args.extend(
            ("INPUT_FILE", "-o OUTPUT_FILE", "[--key-env ENV | --identity-key-env ENV]")
        )
        allowed.update({"out", "key_env", "identity_key_env"})
        return "INPUT_FILE"
    elif canonical == "webui":
        allowed.update({"bind_host", "port", "allow_remote", "once"})
        return None
    elif canonical == "sign":
        usage_args.extend(("MANIFEST_FILE", "--sign-key-env ENV_VAR", "[-o SIGNED_FILE]"))
        allowed.update({"sign_key_env", "out", "force"})
        return "MANIFEST_FILE"
    elif canonical == "verify-sig":
        usage_args.extend(("MANIFEST_FILE", "--verify-pubkey HEX"))
        allowed.update({"verify_pubkey"})
        return "MANIFEST_FILE"
    elif canonical == "tui":
        usage_args.append("[CONTENT_ID]")
        allowed.update(_NETWORK_HELP_DESTS | {"out", "password_env", "once"})
        return "CONTENT_ID"
    return None


def _configure_management_help(
    canonical: str, allowed: set[str], usage_args: list[str]
) -> Optional[str]:
    """Configure required arguments and options for owner-scoped operations."""
    _, _, required = OPERATIONS[canonical]
    allowed.update(_NETWORK_HELP_DESTS)
    if canonical in {"mkdir", "rename", "set", "direct-link", "update-link"}:
        allowed.update({"value", "value_file"})
    if canonical == "set":
        allowed.add("attribute")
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
    if canonical in {"delete-link", "empty-recycle", "set"}:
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
    if canonical in {"delete-link", "empty-recycle"}:
        usage_args.append("--yes")
    elif canonical != "set":
        # `set --attribute expiry` is destructive and keeps --yes.
        allowed.discard("yes")
    return target_name


def _configure_command_help(
    canonical: str, allowed: set[str], usage_args: list[str]
) -> Optional[str]:
    """Choose the argument vocabulary for one canonical command."""
    if canonical in {"info", "download", "upload"}:
        return _configure_transfer_help(canonical, allowed, usage_args)
    if canonical in {"tree", "links", "batch"}:
        return _configure_list_help(canonical, allowed, usage_args)
    if canonical in OPERATIONS:
        return _configure_management_help(canonical, allowed, usage_args)
    return _configure_simple_help(canonical, allowed, usage_args)


def _configured_dests(canonical: str) -> set[str]:
    allowed: set[str] = set()
    _configure_command_help(canonical, allowed, ["gft", canonical])
    return allowed


def semantic_option_dests(canonical: str) -> set[str]:
    """Return the command-specific option dests (everything outside the global set)."""
    configured = _configured_dests(canonical)
    semantic = configured - GLOBAL_OPTION_DESTS
    if _NETWORK_MARKERS <= configured:
        # Commands that walk remote folders can fail on one unsafe name instead of skipping it.
        semantic.add("strict")
    return semantic


def allowed_option_dests(canonical: str) -> set[str]:
    """Return every option dest the canonical command accepts.

    Help and parse-time enforcement share this vocabulary, so a command-specific
    flag is either documented and accepted, or rejected with a message pointing at
    `gft help COMMAND`.
    """
    return set(GLOBAL_OPTION_DESTS) | semantic_option_dests(canonical)


def command_help_text(command: str) -> str:
    from gofile_tool.cli.parser import ALIASES, COMMANDS, build_parser

    """Return focused help for one command while keeping the shared parser contract."""
    from gofile_tool.cli.vocabulary import frontend_command

    command = frontend_command(command)
    if command == "check":
        from gofile_tool.jobs.temp_downloads import _parser

        return _parser().format_help()
    if command == "queue":
        from gofile_tool.jobs.download_queue import queue_parser

        return queue_parser().format_help()
    if command in ("commands", "examples"):
        from gofile_tool.cli.catalog import catalog_parser

        return catalog_parser(command).format_help()
    if command == "profile":
        from gofile_tool.cli.profiles import profile_parser

        return profile_parser().format_help()
    if command == "skill":
        from gofile_tool.cli.skill_cli import skill_parser

        return skill_parser().format_help()
    canonical = ALIASES.get(command, command)
    all_commands = set(COMMANDS + EXTENDED_COMMANDS + list(ALIASES))
    if canonical not in all_commands:
        raise GofileError("INVALID_INPUT", f"Unknown command for help: {command}")

    parser = build_parser()
    parser.prog = f"gft {canonical}"
    parser.description = _HELP_DESCRIPTIONS.get(canonical, f"Run the {canonical} operation.")
    allowed = set(_BASE_HELP_DESTS) | _PRESENTATION_DESTS
    usage_args = ["gft", canonical]
    target_name = "TARGET"

    target_name = _configure_command_help(canonical, allowed, usage_args) or "TARGET"
    if _NETWORK_MARKERS <= allowed:
        allowed.add("strict")
    parser.usage = " ".join(usage_args) + " [OPTIONS]"
    parser.epilog = (
        "Credentials: use GOFILE_TOKEN, --token-file FILE, or --token-stdin; "
        "raw token arguments are not supported.\n"
        "Shared by every command: credential, routing, timeout, retry and output options "
        "(--token-*, --proxy, --auth-mode, --password-env, --export-token, --force, "
        "--browser-no-sandbox, --no-tor, -t/--timeout, --deadline, -r/--retries, "
        "--retry-guest, --adaptive-rate, --json, --format, --no-color, --lang, "
        "--webhook-*, --theme, --width, --rows, --compact).\n"
        "Example: " + _help_example(canonical)
    )
    hide_target = canonical in NO_TARGET or canonical in {"doctor", "guest", "login", "job-status"}
    for action in parser._actions:
        if action.dest == "cmd":
            action.help = argparse.SUPPRESS
        elif action.dest == "target":
            action.metavar = target_name
            action.help = (
                argparse.SUPPRESS if hide_target else "command target shown in the usage line"
            )
        elif action.option_strings and action.dest not in allowed and action.dest != "help":
            action.help = argparse.SUPPRESS
    return parser.format_help()


def _help_example(command: str) -> str:
    examples = {
        "info": "gft info CONTENT_ID --json",
        "download": "gft download CONTENT_ID -o ./downloads",
        "upload": "gft upload ./document.pdf --export-token ./guest.token",
        "tree": "gft tree CONTENT_ID --json",
        "links": "gft links CONTENT_ID --json",
        "schema": "gft schema --json",
        "doctor": "gft doctor --local",
        "completion": "gft completion bash --json",
        "guest": "gft guest --export-token ./guest.token",
        "login": "gft login --export-token ./account.token",
        "batch": "gft batch ./content-ids.txt -o ./downloads",
        "verify": "gft verify ./download.bin --sha256 HEX",
        "account": "gft account --token-file ./account.token",
        "servers": "gft servers --json",
        "mkdir": "gft mkdir PARENT_ID --value '\"folder name\"'",
        "rename": "gft rename CONTENT_ID --value '\"new name\"'",
        "set": "gft set CONTENT_ID --attribute description --value '\"text\"'",
        "copy": "gft copy CONTENT_ID --destination FOLDER_ID",
        "move": "gft move CONTENT_ID --destination FOLDER_ID",
        "import": "gft import CONTENT_ID",
        "search": "gft search FOLDER_ID --query report",
        "direct-link": "gft direct-link CONTENT_ID --value '{\"expireTime\":0}'",
        "update-link": "gft update-link CONTENT_ID --link-id LINK_ID --value '{\"expireTime\":0}'",
        "delete-link": "gft delete-link CONTENT_ID --link-id LINK_ID --yes",
        "restore": "gft restore CONTENT_ID",
        "empty-recycle": "gft empty-recycle --yes",
        "public": "gft public CONTENT_ID [--private]",
        "delete": "gft delete CONTENT_ID --yes",
        "job-status": "gft job-status --job-dir ./jobs",
        "job-reconcile": "gft job-reconcile --job-dir ./jobs --apply --token-file ./account.token",
        "quota": "gft quota --token-file ./account.token --json",
        "clean-locks": "gft clean-locks ./downloads --json",
        "sync": "gft sync ./dataset --folder-id FOLDER_ID --token-file ./account.token",
        "pack-upload": "gft pack-upload ./huge.iso --chunk-size 64MiB --token-file ./account.token",
        "pack-download": "gft pack-download CONTENT_ID -o ./restored --auth-mode quickjs",
        "archive-upload": "gft archive-upload ./src --folder-id FOLDER_ID --token-file ./account.token",
        "archive-download": "gft archive-download CONTENT_ID -o ./extracted --auth-mode quickjs",
        "stream-upload": "tar -czf - ./logs | gft stream-upload --name logs.tar.gz --export-token ./guest.token",
        "stream-download": "gft stream-download CONTENT_ID --auth-mode quickjs > ./output.bin",
        "encrypt": "GFT_KEY='passphrase' gft encrypt ./secret.tar -o ./secret.tar.gftenc --key-env GFT_KEY",
        "decrypt": "GFT_KEY='passphrase' gft decrypt ./secret.tar.gftenc -o ./secret.tar --key-env GFT_KEY",
        "dedup": "gft dedup FOLDER_ID --recursive --token-file ./account.token --json",
        "clone": "gft clone SHARE_CODE --destination FOLDER_ID --token-file ./account.token --json",
        "pack-inspect": "gft pack-inspect CONTENT_ID --auth-mode quickjs --json",
        "archive-extract": "gft archive-extract FOLDER_ID --member src/main.py -o ./out --auth-mode quickjs",
        "repo": "gft repo ./project --repo-action backup --folder-id FOLDER_ID --token-file ./account.token",
        "serve": "gft serve CONTENT_ID --protocol http --port 8080 --auth-mode quickjs",
        "lifecycle": "gft lifecycle FOLDER_ID --lifecycle-action audit --token-file ./account.token",
        "watch": "gft watch ./workspace --folder-id FOLDER_ID --max-cycles 1 --token-file ./account.token",
        "git-lfs": "gft git-lfs FOLDER_ID --lfs-mode config --json",
        "keygen": "gft keygen --key-type ed25519 -o ./signing-key.json",
        "sign": "GFT_SIGN_KEY='...' gft sign ./manifest.json --sign-key-env GFT_SIGN_KEY",
        "verify-sig": "gft verify-sig ./manifest.json --verify-pubkey HEX",
        "tui": "gft tui --once --token-file ./account.token",
        "stop-tor": "gft stop-tor",
    }
    return examples.get(command, f"gft {command} --help")
