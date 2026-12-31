"""Actionable next-step hints for stable error codes (additive envelope field).

The table is deliberately small and fixed: a hint names the flag, command, or file to
inspect next. It never embeds exception detail, URLs from the failure, or account data,
so it is safe to print in every output mode.
"""

from __future__ import annotations

SUGGESTIONS: dict[str, str] = {
    "INVALID_INPUT": (
        "Check the arguments, paths, and operator limits (for example --max-files); "
        "run 'gft help <command>' for the accepted options."
    ),
    "UNSAFE_PATH": (
        "The path crosses a symlink, traversal component, or unsafe name; "
        "choose a destination inside the intended directory."
    ),
    "COLLISION": (
        "The destination already exists; pick another target or remove the existing item "
        "before retrying."
    ),
    "AUTH_REQUIRED": (
        "Provide credentials: export GOFILE_TOKEN, or pass --token-file/--token-pool; "
        "owner operations need an owner token."
    ),
    "POLICY_DENIED": (
        "Edit gft.policy.toml (or pass --policy FILE) to allow this operation, "
        "or set GFT_POLICY_BYPASS=1 for an audited one-off override."
    ),
    "ACCESS_DENIED": (
        "Check the account token, permissions, and content ID; an HTTP 401 does not "
        "confirm whether the content ID exists."
    ),
    "NOT_FOUND": (
        "Confirm the ID or path exists; it may have been deleted, mistyped, or never created."
    ),
    "PREMIUM_REQUIRED": (
        "Gofile gates this operation by account tier; use an account with the required "
        "entitlement or choose a supported operation."
    ),
    "PASSWORD_REQUIRED": "Pass the folder password via --password-env VAR.",  # nosec B105  # help text, not a credential
    "CONTENT_EXPIRED": "The content expired; ask the owner to restore or re-upload it.",
    "CONTENT_FROZEN": (
        "Gofile froze this content; wait for the owner or contact support before retrying."
    ),
    "NETWORK_ERROR": (
        "Check connectivity and proxy settings; retry transient failures with --retries N "
        "or a larger --deadline."
    ),
    "RATE_LIMIT": (
        "Back off and retry; lower --upload-workers/--segments or wait for the rate "
        "window to reset."
    ),
    "DEADLINE": "Raise --deadline for large jobs, or split the work into smaller batches.",
    "BUSY": (
        "Another operation holds a lock; wait for it, or run 'gft clean-locks' to "
        "preview stale lockfiles."
    ),
    "INTEGRITY_ERROR": (
        "A hash check failed; re-run verification and inspect the journal with "
        "'gft job-status' before resuming an upload."
    ),
    "PARTIAL_FAILURE": (
        "Inspect the per-file results or job journal ('gft job-status'), then resume with --resume."
    ),
    "SCHEMA_ERROR": (
        "The upstream payload did not match the expected schema; retry once, then "
        "report the command and timestamp."
    ),
    "API_ERROR": "Gofile returned an error; inspect error.api_status and retry if transient.",
    "FILESYSTEM_ERROR": (
        "Check permissions, free space, and the destination path, then retry the command."
    ),
    "WORKER_ERROR": (
        "A worker crashed; read the warnings, then resume with --resume when a job journal exists."
    ),
    "INTERNAL_ERROR": (
        "Unexpected internal error; rerun with --json and report the error code and message."
    ),
    "WEBSITE_TOKEN_UNAVAILABLE": (
        "Install a token provider: pip install 'gofile-tool[quickjs]' and pass "  # nosec B105  # hint text, not a credential
        "--auth-mode quickjs (or install the browser extra)."
    ),
    "LIMIT_EXCEEDED": (
        "An operator limit was hit; raise the matching limit flag (for example "
        "--max-files/--max-entries) or narrow the selection."
    ),
    "BUDGET_EXCEEDED": "Raise the byte-budget flag or resume the remaining work.",
    "INSUFFICIENT_SPACE": "Free local disk space (or lower any cache quota) and retry.",
    "RESULT_TOO_LARGE": (
        "The result exceeds the output bound; narrow the request with filters or pages, "
        "or use --summary where supported."
    ),
    "APPROVAL_REQUIRED": (
        "Re-run with the required confirmation flag (for example --yes), or approve the "
        "pending action token."
    ),
    "CANCELLED": (
        "Interrupted by SIGINT/SIGTERM; resume with --resume where a job journal exists."
    ),
    "MOUNT_UNAVAILABLE": (
        "Install rclone and retry, or run `gft serve --protocol webdav` and mount the printed "
        "endpoint with the WebDAV client you already have."
    ),
}


def suggestion_for(code: str | None) -> str | None:
    """Return the fixed hint for `code`, or None when the code has no hint."""
    if not code:
        return None
    return SUGGESTIONS.get(code)
