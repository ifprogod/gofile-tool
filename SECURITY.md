# Security model (`0.2.6`)

## Reporting a vulnerability

Report security issues privately through GitHub's private vulnerability reporting:
<https://github.com/ifprogod/gofile-tool/security/advisories/new> (repository → **Security** → **Report a vulnerability**).
Include the affected version or commit, a redacted reproduction, and a harmless fixture when one helps.
Never post live tokens, passphrases, private keys, or private content URLs in a public issue or in the report.
Please allow up to 7 days for an initial reply; the advisory thread is the channel for follow-up.
Only the latest released version receives security fixes.

## Static-analysis triage (CodeQL, `2026-12-20`)

Two `high` alerts are open on the default branch; both are resolved here rather than left
unexplained. Every other CodeQL finding is closed.

| Alert | Location | Resolution |
|---|---|---|
| `py/clear-text-logging-sensitive-data` | `integrations/mcp/launcher.py` startup errors | Startup diagnostics are printed so an operator can fix scopes, roots, or tokens, but the text now passes through `launcher_policy.redact`, which replaces bearer values, `token=`/`password=` pairs, and proxy userinfo with `<redacted>` before anything reaches stderr (`tests/unit/integrations/mcp/test_mcp_launcher_preflight.py`). |
| `py/path-injection` | `transfers/upload.py` (upload source sizing) | Not a defect in this tool: reading the path the operator names on the command line *is* the upload, exactly as `scp` or `curl -T` do. Upload sources are read through the anchored descriptor + `O_NOFOLLOW` layer, and the MCP surface only accepts paths inside `--read-root` (`integrations/mcp/policy.py: allowed_path`). |

## 1. Core security protections implemented and tested

- **POSIX descriptor anchoring and `O_NOFOLLOW`**: upload sources and download destinations use anchored directory file descriptors and `O_NOFOLLOW` (`filesystem/store/store.py`) so a concurrent parent-prefix replacement cannot redirect reads or writes outside the target root. Leaf symlinks, hardlinks, FIFOs, and device nodes are rejected before truncation. The destination directory must be owned by the current user and not group/world writable (`UNSAFE_PATH`).
- **Safe archive extraction (`SafeTarExtractor`)**: `archive-download` (`src/gofile_tool/transfers/archive/`: `tar_safety.py`, `extract.py`, `tar_object.py`) inspects every tar member before extraction and rejects absolute paths, `..` traversal components, symlinks, hardlinks, FIFOs, character/block devices, duplicate members, and unsupported member types. Extracted files get owner-only modes (`0700`/`0600`) without `setuid`/`setgid`/`sticky` bits. Default ceilings are `100,000` members, `16 GiB` per member, and `64 GiB` in total (`LIMIT_EXCEEDED`).
- **Authenticated streaming encryption (`GFTENC01` / `GFTENC02` / `GFTENC03`)**: `encrypt`, `decrypt`, `archive-upload --key-env`, `archive-download --key-env`, `repo --key-env`, `envelope-encrypt`, and `envelope-decrypt` (`src/gofile_tool/transfers/crypto/` and `src/gofile_tool/transfers/envelope/`) use **AES-256-GCM** with:
  - a random `16`-byte salt and a random `12`-byte base nonce;
  - **PBKDF2-HMAC-SHA256 with `200,000` iterations** (`GFTENC01`), or Argon2id (`2` iterations, `2` lanes, `65,536 KiB`) or X25519 recipient encapsulation (`GFTENC02`);
  - `1 MiB` plaintext frames, each with a counter-derived nonce and associated data that binds the magic, frame index, and final-frame flag;
  - a final empty frame whose tag detects truncation as well as byte tampering, so a wrong key, a modified byte, or a cut stream fails as `INTEGRITY_ERROR` at the first bad frame without emitting corrupt plaintext.
  - Encrypted output is written atomically and never overwrites an existing destination (`COLLISION`).
- **Ed25519 manifest signatures**: `sign` / `verify-sig` (`transfers/signing.py`) sign the canonical JSON form of a manifest. Verification requires an explicitly trusted public key (`--verify-pubkey`), rejects a missing envelope, extra envelope fields, and a mismatched embedded key.
- **Isolated `QuickJS` and Chromium sandboxes**:
  - `QuickJSTokenProvider` (`--auth-mode quickjs` / `auto`) downloads `https://gofile.io/js/wt.obf.js` without following redirects (HTTPS `gofile.io` host pin, `8 MiB` cap) and evaluates it inside an embedded QuickJS context with a hard **`64 MiB` memory limit**, a `0.5–5 s` execution limit, and **no filesystem, subprocess, or network bindings**.
  - `BrowserTokenProvider` (`--auth-mode browser`) keeps Chromium's OS sandbox enabled by default, serves only `https://gofile.io/` and the token script through a route handler that aborts every other request, blocks service workers, and uses no persistent profile. `--browser-no-sandbox` always emits a warning.
- **Credential hygiene and multi-token pool protection**:
  - No raw `--token`, password, or encryption-key flag exists on CLI `argv`. Secrets are passed by variable name (`--password-env`, `--key-env`, `--sign-key-env`, …), by `0600` file, by keyring reference, or through `stdin`.
  - `--token-file` and `--token-pool` reject symlinks, non-regular files, and group/world-accessible files on POSIX. A pool is capped at `1 MiB` and `10,000` tokens.
  - `--export-token` is create-only (`O_EXCL`, mode `0600`) unless `--force`; with `--force` the replacement is staged in the destination directory and never truncates the old file before the new token is persisted.
  - The API transport does not follow redirects. The main download path follows at most `6` redirects manually and re-validates every hop with `trusted_download_url` (HTTPS, `*.gofile.io`, no credentials, port `443`) before sending the account cookie. Auxiliary Range/manifest fetches (archive member, pack, repository objects) let `requests` follow redirects; the pinned `requests` release drops an explicit `Cookie` header on redirect.
  - Unknown `api_status` strings are masked to `null`, response bodies are never echoed in error messages, and management results are stripped of `token`, `_token`, `password`, `authorization`, `auth`, `cookie`, and `secret` fields.
  - Supervisor worker `stderr` is never forwarded verbatim; only the fixed warning “Worker stderr omitted to prevent sensitive data exposure” is emitted.
- **Zero-litter runtime locks**: on POSIX, advisory lock files live in `{tempdir}/gft-locks-{uid}` (`0700`), named `{st_dev}-{st_ino}-{sha256(leaf)[:24]}.lock` (`0600`), so destination directories never accumulate `.gft-lock-*` sidecars. `gft clean-locks` removes only unheld locks.
- **Crash-safe journals (`json` and `sqlite`)**: an uncertain `inflight` mutation is never blindly replayed. `gft job-reconcile` verifies remote `(name, size, md5)` metadata, refuses ambiguous matches, and writes a timestamped backup before changing journal state. A resumed job is bound to source, destination, plan, account digest, and per-file hashes.
- **Explicit confirmation for destructive operations**: `delete`, `delete-link`, `empty-recycle`, `set --attribute expiry`, `sync --mirror`, `dedup --apply`, `lifecycle --lifecycle-action keepalive`, and `repo --prune` require `--yes`.
- **Fail-closed option policy**: a flag a command does not use is rejected with `INVALID_INPUT` instead of being ignored, so a typo in a safety flag cannot silently change behaviour.

## 2. MCP and bundled Agent Skill boundaries

- **`gft-mcp` startup policy**: every capability is fixed by the operator at process startup and is never controllable by model tool arguments.
  - Local tools: `gofile_plan_upload`, `gofile_job_status` (always, under `--read-root`).
  - Network tools require `--allow-network` and `GOFILE_TOKEN`: `gofile_info`; `--allow-tree` → `gofile_tree`; `--allow-account` → `gofile_quota`, `gofile_dedup`; `--allow-pack` → `gofile_pack_inspect`; `--allow-repo` → `gofile_repo_snapshots`; `--download-root` → `gofile_download`; `--allow-upload --upload-folder-id UUID` → `gofile_upload` (forced `public=False`).
  - `--allow-resources` registers the read-only `gofile://content/{code}` preview (`<= 64 KiB`).
  - There are no delete or publish tools.
  - `--scope` restricts the server to named scopes; every enabled tool must be covered, otherwise startup fails. Delete and admin scopes require single-use approval tokens when a `ScopePolicy` is embedded.
  - Operational caps are operator-controlled: `--max-plan-files`, `--max-file-bytes`, `--download-workers`, `--download-segments`, `--download-rate`, `--request-timeout`, `--operation-deadline`, `--retries`, `--max-concurrent`, `--max-result-bytes`.
  - `--transport streamable-http` binds an explicit policy: `--host`/`--port`/`--path` default to `127.0.0.1:8000/mcp` and are rejected with `stdio`; a loopback bind validates `Host` (`421`) and `Origin` (`403`) to block DNS rebinding. Any policy error prints `Invalid MCP policy: …` and exits `2` before the server starts.
- **Bundled Agent Skill (`skills/gofile-tool/` and `gft skill`)**: `gft skill check` validates the `SKILL.md` frontmatter and `package_version`, and AST-parses the three helper scripts offline. `gft skill install` refuses a symlink parent or target and refuses an existing directory unless `--force` is given. The repository copy and the packaged copy are kept byte-identical by a layout contract.

## 3. Remaining operational boundaries

- Windows is not supported. Its portable guards only check regular-file status and locks, which is weaker than POSIX `openat`/`O_NOFOLLOW` against concurrent reparse-point races.
- Server-provided MD5 verifies transfer integrity against Gofile metadata; it is not collision resistance or malware safety. Use `GFTENC01`/`GFTENC02` (`--key-env`) or `gft verify FILE --sha256 HEX` when cryptographic authenticity is required.
- `CONTENT_FROZEN` and `PREMIUM_REQUIRED` are enforced by the service. The tool reports them and never attempts to bypass access, password, Premium, or quota restrictions.
- Container deployments using `--auth-mode quickjs` work with the default Docker seccomp profile, `--read-only`, and unprivileged UID `10001:10001`; `--auth-mode browser` may require `docker/seccomp-chromium.json` (`docker/README.md`). Never use `--privileged` or a silent `--browser-no-sandbox` in production.
- The upstream `restore` and `empty-recycle` endpoints are experimental and may be unavailable. A call that completes carries the warning `Upstream Gofile recycle/restore endpoint is experimental and may be unavailable`; a call that fails reports only its error envelope.

## Independent verification (2026-12-20)

Re-runnable checks executed against this tree by an independent audit session; every command below passed and none used live Gofile credentials:

- `gitleaks detect --source . --log-opts=--all` — `0` findings across all `172` commits.
- `pip-audit` over the pinned runtime dependency set in `constraints/` — `0` known CVEs.
- Reproducible build: two `python -m build` runs with a fixed `SOURCE_DATE_EPOCH` produce byte-identical wheel and sdist hashes; `twine check --strict` passes on both artifacts.
- SBOM: `cyclonedx-bom==8.0.1` generates `release-sbom.cdx.json` in the Release workflow from an isolated wheel install, with `bom_ref == component.purl`, and attaches it to the GitHub Release.
- Fuzz corpus of `106` malformed CLI invocations returns documented error messages within a `10 s` deadline — `0` crashes.
- `python tools/quality/complexity_gate.py` enforces the cyclomatic-complexity ratchet in `tools/dev.py check` so refactors cannot reintroduce unbounded complexity growth.
