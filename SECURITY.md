# Security model (`0.2.3`)

Report security issues privately to the project maintainer through an agreed channel with a harmless fixture and redacted reproduction — never post live tokens, passphrases, or private content URLs in public issues.

## 1. Core Security Protections Implemented & Tested

- **POSIX Descriptor Anchoring & `O_NOFOLLOW`**: Upload sources and download destinations use anchored directory file descriptors and `O_NOFOLLOW` so concurrent parent-prefix replacement cannot redirect reads or writes outside the target root. Leaf symlinks, hardlinks, FIFOs, and device nodes are rejected before truncation.
- **Safe Archive Extraction (`SafeTarExtractor`)**: `archive-download` (`src/gofile_tool/transfers/archive.py`) inspects every tar member before extraction, rejecting absolute paths, `..` traversal components, symlinks, hardlinks, FIFOs, character/block devices, and stripping `setuid`/`setgid`/`sticky` mode bits.
- **Authenticated Streaming Encryption (`GFTENC01`)**: `encrypt`, `decrypt`, `archive-upload --key-env`, and `archive-download --key-env` (`src/gofile_tool/crypto.py`) use **AES-256-GCM** with **PBKDF2-HMAC-SHA256 (`600,000` iterations)**, random 16-byte salt, random 8-byte nonce prefix + 32-bit big-endian chunk counter (`4 MiB` chunks), and a final empty EOF authentication tag to detect both byte tampering and stream truncation immediately.
- **Isolated `QuickJS` & Chromium Sandboxes**:
  - `QuickJSTokenProvider` (`--auth-mode quickjs` / `auto`) evaluates Gofile's `wt.obf.js` (`8 MiB` download cap, HTTPS `gofile.io` host pin) inside an embedded QuickJS context with a hard **`64 MiB` memory limit**, strict execution timeout, and **zero filesystem, subprocess, or network bindings**.
  - `BrowserTokenProvider` (`--auth-mode browser`) keeps Chromium's OS sandbox enabled by default with route allowlisting and no persistent profile.
- **Credential Hygiene & Multi-Token Pool Protection**:
  - No raw `--token`, password, or encryption key flags exist on CLI `argv`.
  - `--token-file` and `--token-pool` reject symlinks and group/world-accessible files on POSIX (`0600` required).
  - `--export-token` writes `0600` create-only files before performing guest uploads so management credentials survive mid-transfer interruptions.
  - Redirects forward account cookies only to validated HTTPS `*.gofile.io` hosts; unknown `api_status` strings and direct-link `auth` fields are redacted from output envelopes.
- **Zero-Litter Runtime Locks**: On POSIX, advisory lockfiles are isolated inside `/tmp/gft-locks-{uid}` (`0700`) keyed by `SHA-256(dev:ino:path)` so destination directories never accumulate `.gft-lock-*` sidecars.
- **Crash-Safe Journals (`json` & `sqlite`)**: Uncertain `inflight` mutations are never blindly replayed; `gft job-reconcile` verifies remote `(name, size, md5)` metadata and saves a timestamped backup before updating journal state. Destructive remote operations (`delete`, `delete-link`, `empty-recycle`, `sync --mirror`, `dedup --apply`, and `set --attribute expiry`) require explicit `--yes`.

## 2. MCP & Bundled Agent Skill Boundaries

- **`gft-mcp` Startup Policy**: Filesystem roots (`--read-root`, `--download-root`), network access (`--allow-network`), tree/account inspection (`--allow-tree`, `--allow-account`), and scoped single-folder uploads (`--allow-upload --upload-folder-id UUID`, forced `public=False`) are fixed by the operator at process startup — never controllable by model tool arguments. Delete and publish operations are never exposed over MCP.
- **Bundled Agent Skill (`skills/gofile-tool/` & `gft skill`)**: Validated offline by `gft skill check` (AST-parsing helper scripts and verifying frontmatter/version parity); `gft skill install` refuses symlink parents/targets and existing directories unless `--force` is supplied.

## 3. Remaining Operational Boundaries

- Windows portable guards check regular-file status and locks, which are weaker than POSIX `openat`/`O_NOFOLLOW` against concurrent reparse-point races.
- Server-provided MD5 verifies transfer integrity against Gofile metadata, not adversarial collision resistance or malware safety; use `GFTENC01` (`--key-env`) or `gft verify FILE --sha256 HEX` when cryptographic authenticity is required.
- Container deployments using `--auth-mode quickjs` work with default Docker seccomp, `--read-only`, and unprivileged UID `10001:10001`; `--auth-mode browser` may require `docker/seccomp-chromium.json` (`docker/README.md`). Never use `--privileged` or silent `--browser-no-sandbox` in production.
