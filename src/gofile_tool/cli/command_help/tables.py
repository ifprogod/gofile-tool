"""Static help tables: descriptions, option groups, and semantic markers."""

_HELP_DESCRIPTIONS = {
    "info": "Read content metadata. A 401 response is not proof that a content ID exists.",
    "download": "Download accessible files without overwriting existing destinations.",
    "upload": (
        "Upload one file or explicitly plan/run a recursive upload job. Guest uploads require "
        "--export-token FILE; recursive uploads require --folder-id and --job-dir."
    ),
    "public": "Change the public attribute on content you own; effective read access is decided by Gofile.",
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
    "verify": "Calculate a local file's SHA-256 and optionally compare --sha256.",
    "schema": "Print the versioned JSON response schema.",
    "version": "Print the build, interpreter, install path, and optional extras; no network access.",
    "env": (
        "Print the resolved configuration a run would use: credential source, policy and profile "
        "paths, proxy shape, and which GFT/GOFILE variables are set (values are never printed)."
    ),
    "link-info": (
        "Describe a Gofile share URL or content code offline: kind, extracted code, canonical URL, "
        "and whether the string is even usable; no request is made."
    ),
    "update-check": (
        "Compare the installed version with the latest release published on PyPI: one fixed HTTPS "
        "request, redirects refused, no token, and the response body is never echoed."
    ),
    "support-bundle": (
        "Write a redacted diagnostics bundle (version, environment, manifest with SHA-256) to a "
        "directory for a bug report; credential bytes are never included."
    ),
    "account": "Read account details using an owner token.",
    "servers": "List service servers; no owner token is required.",
    "register": "Request a passwordless sign-in link for a standard Gofile account.",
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
    "restore": "Restore content from the recycle bin (experimental upstream endpoint; the call may be unavailable).",
    "empty-recycle": "Empty the recycle bin; destructive (experimental upstream endpoint; the call may be unavailable).",
    "reset-token": "Invalidate the current account token immediately; destructive (the old token stops working at once and no replacement is issued).",
    "quota": "Inspect storage usage and sliding 30-day ipTraffic usage.",
    "job-reconcile": "Reconcile uncertain inflight upload records against remote metadata.",
    "clean-locks": "Preview idle GFT lockfiles; remove them only when --apply is specified.",
    "history": "Look up which job uploaded a file and what its remote content id is.",
    "state": (
        "Inventory the local state gft keeps (journals, queue, locks, cache, profiles, policy) "
        "without opening a client, reading a token, or creating anything."
    ),
    "daemon": "Run a long-lived loop of scheduled commands from a config file with a JSONL journal; stops cleanly on SIGTERM.",
    "cleanup": (
        "Preview or remove orphaned gft-download-check-* temporary directories left by a "
        "killed process, plus stale pack-upload resume journals (--resume-older-than, "
        "default 30d); deletion requires --apply."
    ),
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
    "cache": "Inspect or purge the local content-addressed blob cache (stats, purge).",
    "clone": "Server-side cloud copy of a public share code/URL or UUID into an owned folder.",
    "pack-inspect": "Inspect a remote .gftpack manifest and optional Ed25519 signature without downloading parts.",
    "pack-heal": "Repair a remote .gftpack by re-uploading missing shards from the local original or Reed-Solomon parity.",
    "archive-extract": "Extract a single member from a remote .tar + .gftidx.json archive via HTTP Range; the target is the folder holding the archive and its index.",
    "repo": "Manage FastCDC content-defined deduplicated backup snapshots (init, backup, snapshots, restore, check).",
    "serve": "Run a local HTTP 206 Range, WebDAV, or S3-compatible gateway over Gofile content.",
    "lifecycle": "Audit expiring content, extend keepalive windows, or heal drift from a local mirror.",
    "watch": "Watch a local directory and incrementally push changes to an owned Gofile folder.",
    "git-lfs": (
        "Generate Git LFS standalone agent config, or run the JSONL custom transfer agent "
        "(transfer mode speaks JSON-Lines on stdin/stdout: --json is ignored and a failure "
        "envelope goes to stderr)."
    ),
    "keygen": "Generate an X25519 encryption keypair or Ed25519 manifest-signing keypair; -o saves a JSON object (algorithm, public_key, private_key), not raw hex.",
    "sign": "Sign a JSON manifest with an Ed25519 private key (in place, or to -o with --force to replace).",
    "verify-sig": "Verify an Ed25519-signed JSON manifest against a trusted public key.",
    "tui": "Open the dual-pane Rich terminal explorer and quota dashboard.",
    "backup-run": "Run a declarative JSON/TOML backup job against an owned Gofile folder.",
    "backup-drill": "Restore the latest backup into an isolated directory and compare every file.",
    "schedule": "Run a declarative backup job on its interval, once or for bounded cycles.",
    "schedule-recipe": "Render verified systemd, launchd, or Windows schedule units for a recurring gft command; no state kept.",
    "plugin-list": "List built-in storage plugins and the semver plugin API version.",
    "controlplane-user-add": "Create an RBAC principal and print its one-time token.",
    "audit-verify": "Verify the hash chain of a control-plane audit JSONL file.",
    "envelope-encrypt": "Encrypt one file for multiple passphrases/X25519 recipients (GFTENC03).",
    "envelope-decrypt": "Decrypt a GFTENC03 envelope using a passphrase or X25519 private key.",
    "webui": "Run the local read-only web console with a per-process access token.",
}


_BASE_HELP_DESTS = {
    "json",
    "format",
    "no_color",
    "lang",
    "webhook_url",
    "webhook_secret_env",
    "policy",
}


_PRESENTATION_DESTS = {"theme", "width", "rows", "compact"}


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


_LIMIT_DESTS = {"timeout", "deadline", "retries", "retry_guest", "adaptive_rate", "max_rps"}


GLOBAL_OPTION_DESTS = _BASE_HELP_DESTS | _PRESENTATION_DESTS | _CREDENTIAL_DESTS | _LIMIT_DESTS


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
    "delete_after_expiry",
    "email",
    "yes",
}
