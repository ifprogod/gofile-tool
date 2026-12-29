# Migration guide (`0.1.0` → `0.2.7`)

## Compatibility change in `0.2.5`

Version `0.2.5` raises the project-wide minimum from Python 3.9 to Python 3.11 and moves the optional MCP integration from SDK 2.3.x to 2.4.x. Python 3.9 and 3.10 environments must stay on the previous compatible release; this is a breaking support-policy change, not a transparent dependency-only update. The complete MCP suite passed against SDK 2.4.0; the full test suite also passed on Linux/Python 3.11, 3.12, 3.13, and 3.14, and `tools/dev.py check` passed on Python 3.13 with 100% statement/branch coverage. Local wheel/sdist builds, archive hygiene, `twine check`, two-build normalized parity, clean-wheel smoke tests, CycloneDX SBOM generation, and checksum verification passed. Provenance, SBOM, and SHA-256 checksums ship with the `v0.2.5` GitHub Release, and publication goes through PyPI Trusted Publishing.

---

## `0.2.6` → `0.2.7`

No compatibility change for existing scripts: `0.2.7` adds features, documentation, and fixes only.
New surface: `--stream-json` on `sync`, `pack-upload`, `pack-download`, `archive-upload`,
`archive-download`, `stream-upload`, `stream-download`, `dedup`, `repo`, `backup-run`,
`backup-drill`, `lifecycle`, `batch`, `pack-heal` and `verify`; `gft state` (read-only inventory of
every state directory), `gft history`, `gft webui`, and `gft cleanup` pruning stale `pack-upload`
resume journals by default (`--resume-older-than`, default `30d`, preview unless `--apply`); two
read-only MCP tools (`gofile_search`, `gofile_links`), taking the MCP surface to 12 tools, 4
resources and 3 prompts; a `PLATFORM_SUPPORT` check in `gft doctor`; and the complete Vietnamese
runtime-message catalogue. Flags, defaults, exit codes, envelope `schema_version: "1"`,
`GFTENC01`/`GFTENC02` files, `.gftpack.json` manifests, SQLite/JSON upload journals,
`download_queue` directories, and default `gft-mcp` startup configurations are unchanged — the new
`--stream-json` events are written *before* the unchanged final envelope.

Two behaviour changes to know about: concurrent `pack-upload` runs on one source now fail fast with
`BUSY` instead of interleaving journal writes (serialize the runs, or let the first one finish), and
`gft history`/`gft state` treat an unknown local path as `NOT_FOUND` rather than a generic error.

## `0.2.5` → `0.2.6`

No compatibility change: `0.2.6` adds features, documentation, and fixes only. The notable
additions are `pack-upload` resume journals (an interrupted pack re-verifies recorded parts and
uploads only the missing ones), `gft reset-token`, `gft daemon`, `gft schedule-recipe`, the legacy
`sse` MCP transport with opt-in bearer auth and transfer-progress notifications, tier-aware
`gft account` diagnostics for free vs Premium accounts, and a main help output grouped by area.
Flags, defaults, exit codes, envelope `schema_version: "1"`, `GFTENC01`/`GFTENC02` files,
`.gftpack.json` manifests, SQLite/JSON upload journals, `download_queue` directories, and default
`gft-mcp` startup configurations are unchanged, so an existing script needs no edit. Work merged on `main` after that release is additive in the same way and ships as `0.2.7` —
see the [CHANGELOG](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md).

## `0.2.3` → `0.2.4`

Version `0.2.4` changes no CLI, SDK, MCP, or file-format behaviour: every `0.2.3` script, JSON envelope (`schema_version: "1"`), encrypted file, pack manifest, upload journal, and `gft-mcp` startup configuration keeps working. It fixes the import failure on a Python built without hard links (Termux on Android), where `import gofile_tool` raised `AttributeError: module 'os' has no attribute 'link'`; file publication now goes through `gofile_tool.filesystem.publish.link_noreplace` and still never replaces an existing destination.

See the [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) for the full list.

---

## `0.2.3 beta thử nghiệm 5` → `0.2.3`

Version `0.2.3` changes no existing CLI, SDK, MCP, or file-format behaviour: every `0.2.3 beta thử nghiệm 5` script, JSON envelope (`schema_version: "1"`), encrypted file, pack manifest, upload journal, and `gft-mcp` startup configuration keeps working. It adds `gft job-status --summary` (journal counts without decoding the ledger) and `gofile_tool.transfers.crypto.read_header` (one key derivation per stream). Runtime modules of `400` lines or more became packages behind façades that re-export the names the former modules exposed, every public definition of the internal modules gained a docstring, and `docs/reference/limits.md` now lists every runtime limit. Contributors who run tests or read documents by an old path must use the [path map](../development/layout-map.md).

See the [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) for the full list.

---

## `0.2.3 beta thử nghiệm 4` → `0.2.3 beta thử nghiệm 5`

Version `0.2.3 beta thử nghiệm 5` changes no CLI, SDK, MCP, or file-format behaviour: every `0.2.3 beta thử nghiệm 4` script, JSON envelope (`schema_version: "1"`), encrypted file, pack manifest, upload journal, and `gft-mcp` startup configuration keeps working. Only the repository layout changed: test modules moved into `tests/unit/<package>/`, `tests/contract/`, and `tests/regression/`, and the operations guide moved under `docs/guides/`. Contributors who run tests or read documents by an old path must use the [path map](../development/layout-map.md).

See the [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) for the full list.

---

## `0.2.3 beta thử nghiệm 3` → `0.2.3 beta thử nghiệm 4`

Version `0.2.3 beta thử nghiệm 4` is a cross-process hardening release: `0.2.3 beta thử nghiệm 3` CLI scripts, JSON envelopes (`schema_version: "1"`), encrypted files, pack manifests, upload journals, and `gft-mcp` startup configurations keep working. Three behaviour changes matter when upgrading:

1. **`gft-mcp --host` must be an IP literal or a hostname.** `host:port` forms and other malformed values are rejected at startup (exit code 2), and an unresolvable host or a port already in use is reported as `Invalid MCP policy` (exit code 2) instead of a bare exit status.
2. **A loopback `streamable-http` bind now validates `Host` and `Origin`.** A local client must reach it as `127.0.0.1`, `localhost`, or the bound loopback address; another name is answered with `421`, and a foreign `Origin` with `403`. A non-loopback bind is unchanged and still warned about.
3. **`audit-verify` tolerates a record that is still being written.** A final fragment without its newline is ignored by readers; `append` still refuses to extend such a log, so repair the file before adding records.

See the [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) for the full list.

---

## `0.2.3 beta thử nghiệm 2` → `0.2.3 beta thử nghiệm 3`

Version `0.2.3 beta thử nghiệm 3` is a follow-up hardening release: `0.2.3 beta thử nghiệm 2` CLI scripts, JSON envelopes (`schema_version: "1"`), encrypted files, pack manifests, upload journals, and `gft-mcp` startup configurations keep working. Two behaviour changes matter when upgrading:

1. **`gft-mcp --host`, `--port`, and `--path` require `--transport streamable-http`.** Passing them with the default `stdio` transport is rejected (exit code 2) instead of silently ignored; without them the HTTP transport binds `127.0.0.1:8000/mcp` explicitly rather than relying on SDK defaults.
2. **A file that vanishes during `sync` is skipped, not fatal.** `gft sync` lists the paths in `vanished`; with `--mirror` the remote object of a vanished file is kept until the next run.

The MCP tool `gofile_repo_snapshots` accepts the new optional `key_env` argument for encrypted repositories, and control-plane principals are now stored next to the audit log (`<audit>.principals.json`, mode `0600`) instead of living only in memory.

See the [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) for the full list.

---

## `0.2.3 beta thử nghiệm 1` → `0.2.3 beta thử nghiệm 2`

Version `0.2.3 beta thử nghiệm 2` is a security and reliability release: `0.2.3 beta thử nghiệm 1` CLI scripts, JSON envelopes (`schema_version: "1"`), encrypted files, pack manifests, upload journals, and `gft-mcp` startup configurations keep working. Two behaviour changes matter when upgrading:

1. **Encrypted repositories need `--key-env` for `snapshots` and `check`.** Snapshot metadata is now stored encrypted, so `gft repo --repo-action snapshots` and `gft repo --repo-action check` (with or without `--prune`) return `AUTH_REQUIRED` (exit code 3) until the passphrase is supplied. Pass the same `--key-env` variable used for `backup` and `restore`. Plaintext repositories, and legacy plaintext snapshot documents read with the key, are unaffected. The MCP tool `gofile_repo_snapshots` has no key parameter and therefore only works with plaintext repositories.
2. **Options a command does not use are rejected.** The parser fails closed with `INVALID_INPUT` (exit code 2) and the message `Option(s) not used by 'gft <cmd>': <flags>. Run 'gft help <cmd>' for its options.` instead of silently accepting stray flags; remove them from scripts. `gft help <cmd>` lists the accepted options.

See the [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) for the full list of audit fixes.

---
## `0.2.3` → `0.2.3 beta thử nghiệm 1`

Version `0.2.3 beta thử nghiệm 1` is **100% backward-compatible** with `0.2.3` CLI scripts, JSON envelopes (`schema_version: "1"`), `GFTENC01` encrypted files, `.gftpack.json` manifests, SQLite/JSON upload journals, and `gft-mcp` default 4-tool / 8-tool startup configurations, while keeping the original four core dependencies (`requests`, `PySocks`, `requests-toolbelt`, `rich`). The hardening update additionally uses `defusedxml` for WebDAV XML parsing so DTD/entity attacks are rejected before data reaches storage plugins.

### New capabilities in `0.2.3 beta thử nghiệm 1`

1. **FastCDC Deduplicated Backup Repository (`gft repo`)**: `init`, `backup`, `snapshots`, `restore`, and `check --prune --yes` with Gear rolling-hash deduplication, optional encryption, and Ed25519 manifest signatures.
2. **Reed-Solomon Erasure Coding & Zero-Staging Direct Unpack**: `pack-upload --parity-shards N`, `pack-inspect`, and `pack-download --direct-unpack` (`0 bytes` temp staging disk via parallel `os.pwrite`).
3. **`GFTENC02` (`argon2id`, `X25519`, `AES-GCM-SIV`) & Ed25519 Signing**: `gft keygen`, `gft sign`, `gft verify-sig`, random-access `decrypt_range`, and `--resume-segments` `.part.gftseg` download checkpoints.
4. **Local Protocol Gateways (`gft serve`), Git LFS, Watch, Lifecycle & TUI**: `gft serve --protocol http|webdav|s3`, `gft git-lfs`, `gft watch`, `gft lifecycle`, `--webhook-url`, and `gft tui`.
5. **`AsyncGofile` HTTP/2, AIMD Congestion Control, OS Keyring & MCP v2**: optional extras `http2`, `zstd`, `keyring`, `all`, plus `gft-mcp --allow-pack --allow-repo --allow-resources --transport streamable-http`.

---

## `0.2.2` → `0.2.3`

Version `0.2.3` is **100% backward-compatible** with existing `0.2.2` CLI scripts, JSON envelopes (`schema_version: "1"`), `profiles.json` files, `state.part.json` upload journals, and `download_queue` directories, while unlocking major performance, scale, and workflow upgrades:

### Recommended upgrades when moving from `0.2.2` to `0.2.3`

1. **Switch container/CI authentication from Chromium to QuickJS (~80 ms script evaluation)**:
   - Install `python -m pip install 'gofile-tool[quickjs,crypto]'` and pass `--auth-mode quickjs` or `--auth-mode auto` (`Gofile(..., auth_mode="auto")` in Python). You no longer need Playwright Chromium or custom Docker seccomp profiles unless you specifically choose `--auth-mode browser`.
2. **Adopt `with Gofile(...) as client:` in Python (SDK v2)**:
   - `Gofile` now supports context-manager lifecycle cleanup for its persistent `HTTPAdapter(64, 1024)` connection pool, `TokenPool` (`token_pool=[...]`), byte-level `progress_callback`, and first-class methods: `stream_upload`, `stream_download`, `archive_upload`, `archive_download`, `pack_upload`, `pack_download`, `sync_push`, `sync_pull`, `sync_bidirectional`, `dedup`, `clone`, `quota`, and `reconcile_job`.
3. **Use `--journal-backend sqlite` and `gft job-reconcile` for large recursive uploads**:
   - Existing `state.part.json` journals continue to work (now raised to `512 MiB` and `10,000,000` files). New large jobs should pass `--journal-backend sqlite --upload-workers 32` for O(1) WAL checkpoints, and use `gft job-reconcile --job-dir DIR --apply` instead of manual inspection after crashes.
4. **Use first-class `gft queue` and `gft skill`**:
   - `python -m gofile_tool.jobs.download_queue` remains supported, and `gft queue` (`gft q`) is now available directly on `gft` with `gft queue drain --jobs 1..128`.
   - Run `gft skill install -o ~/.claude/skills --force` to install the official bundled Agent Skill.
5. **Expanded MCP server (`gft-mcp`)**:
   - Default `gft-mcp --read-root DIR` still exposes only the 2 offline tools (`gofile_plan_upload`, `gofile_job_status`), and `--allow-network --download-root DIR` still exposes the same 4 tools as `0.2.2`. New opt-in startup flags `--allow-tree` (`gofile_tree`), `--allow-account` (`gofile_quota`, `gofile_dedup`), and `--allow-upload --upload-folder-id UUID` (`gofile_upload`) expand the server up to 8 operator-scoped tools.

---

## `0.2.1` → `0.2.2`

- The `[mcp]` extra moved from MCP Python SDK `1.30` to `2.3` (`>=2.3,<2.4`, Python `>=3.10`). Direct Python SDK consumers migrating custom wrappers must replace `FastMCP` with `MCPServer` and convert camelCase attributes to snake_case.
- Added `gft check` / `gft ck`, `gft profile` (`pf`, `config`), `gft commands` / `gft examples`, `doctor --local`, `doctor --network-only`, and the persistent `download_queue`.
- HTTP 200 with `error-notOwner`, `error-owner`, or `error-limits` maps to `ACCESS_DENIED` (exit code `3`).
- Management outputs redact `auth` fields while preserving `directLink` URLs.

---

## `0.2.0` → `0.2.1`

- Added English/Vietnamese localization (`--lang vi`, `GFT_LANG=vi`) for `error.message` and `warnings` while keeping `error.code` and `str(error)` in English.
- Guest `--export-token` files became create-only (`COLLISION` unless `--force`).
- Raw `--token` CLI argv flags were removed in favor of `--token-file`, `--token-pool`, `GOFILE_TOKEN`, or `--token-stdin`.
- HTTP 401/403 with `error-notPremium` maps to `ACCESS_DENIED` rather than claiming the content ID exists.

---

## `0.1.0` → `0.2.0`

| Previous `0.1.0` behavior | `0.2.x` behavior |
|---|---|
| Long `gofile-tool` command only | Short `gft` primary CLI (`gofile-tool` and `gf` remain aliases) |
| Implicit `pip`/`apt`/`brew`/Tor actions | Removed; dependencies and `--proxy` are explicit |
| `_token` echoed in JSON output | Removed; use `--export-token FILE` (`0600`) |
| Uploads made public implicitly | Explicit `--public` required |
| Overwrote differing existing files | Raises `COLLISION` without clobbering |
| Cooperative CLI timeout only | Hard process-tree supervisor deadline watchdog |

Read [the automation contract](../reference/automation-contract.md) and [API compatibility](gofile-api-compatibility.md) before upgrading automated pipelines.

---

## Migrating from other Gofile uploaders

If you are moving from `gofilepy`, `pygofile`, or a hand-rolled `curl` script, these three patterns map common workflows directly to documented `gft` flags (no raw token on argv).

### 1. One-off upload

```bash
# Before (curl)
curl -sS -F "file=@./photo.jpg" -F "folderId=FOLDER_ID" https://upload.gofile.io/uploadfile

# After (gft)
gft upload ./photo.jpg --folder-id FOLDER_ID --json
```

See [CLI upload](cli-upload.md) for `--token-file`, `--public`, and remote hash verification.

### 2. Folder upload with resume

```bash
# Before (shell loop / gofilepy script with no crash recovery)
for f in ./dataset/*; do curl -sS -F "file=@$f" -F "folderId=FOLDER_ID" https://upload.gofile.io/uploadfile; done

# After (gft — crash-safe journal + resume)
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --upload-workers 8 --json
# Resume after an interruption:
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --resume --auth-mode quickjs --token-file ./acc1.token --json
```

See [CLI upload](cli-upload.md) and [CLI workflows](cli-workflows.md) for `job-status`, `job-reconcile`, and `--journal-backend sqlite`.

### 3. Scripted download

```bash
# Before (curl)
curl -fsSL -o ./downloads/archive.bin "https://store1.gofile.io/download/web/CONTENT_ID/archive.bin"

# After (gft — collision-safe, verified download)
gft download CONTENT_ID -o ./downloads --auth-mode quickjs --json
```

See [Downloads](downloads.md) for `--segments`, `--resume-segments`, and `--use-cache`.
