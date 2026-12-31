# CLI reference (`0.2.8`)

![Actual Rich-rendered sample output](../assets/cli-preview.svg)

`gft COMMAND [TARGET] [OPTIONS]` (`gofile-tool` and `gf` are full aliases). Use `gft help COMMAND` or `gft COMMAND --help` for focused command syntax, required flags, and examples, or `gft commands` / `gft examples` for offline discovery.

## 1. Command Groups and Discovery

`gft commands` and `gft examples` run fully offline (`data.network_access` is `false`): they never create a client, an account, or a credential. `gft commands --json` lists the `75` catalogued commands; `gft commands --group GROUP` and `gft commands --search TEXT` filter the catalogue; `gft commands --count` prints only how many commands match the filters (for automation that needs a number, not rows).

| Group | Commands (aliases) |
|---|---|
| `transfer` | `download` (`d`, `dl`), `upload` (`u`, `up`), `sync`, `watch` (`wt`), `repo` (`rp`), `pack-upload` (`pu`), `pack-download` (`pd`), `pack-heal`, `archive-upload` (`au`), `archive-download` (`ad`), `archive-extract` (`ae`), `stream-upload` (`su`), `stream-download` (`sd`), `git-lfs`, `batch`, `queue` (`q`), `check` (`ck`) |
| `inspect` | `info` (`i`, `ls`), `tree`, `links`, `pack-inspect` (`pi`), `verify`, `quota`, `tui` |
| `account` | `guest`, `login`, `register`, `account`, `servers`, `reset-token` (destructive) |
| `manage` | `mkdir`, `rename`, `set`, `copy`, `clone` (`cl`), `move`, `import`, `search`, `dedup` (`dd`), `lifecycle` (`lc`), `public`, `delete` (`rm`), `restore` (experimental upstream endpoint), `empty-recycle` (experimental upstream endpoint, destructive) |
| `links` | `direct-link`, `update-link`, `delete-link`, `serve` (`sv`) |
| `crypto` | `encrypt` (`enc`), `decrypt` (`dec`), `keygen` (`kg`), `sign`, `verify-sig` |
| `local` | `doctor`, `job-status`, `job-reconcile` (`reconcile`), `clean-locks`, `history`, `state`, `webui` (`ui`), `cleanup`, `skill` (`sk`), `plugin`, `schema`, `completion`, `profile` (`config`, `pf`, `profiles`), `commands`, `examples`, `version`, `env`, `support-bundle`, `mcp`, `link-info`, `update-check` |
| `legacy` | `stop-tor` (compatibility notice only; Tor is never managed) |

The parser additionally accepts eleven **expansion commands** that are not part of the `gft commands` catalogue — `daemon`, `cache`, `backup-run` (`bj`), `backup-drill` (`bd`), `schedule` (`sch`), `schedule-recipe`, `plugin-list`, `controlplane-user-add`, `audit-verify`, `envelope-encrypt` (`encm`), and `envelope-decrypt` (`decm`); see [section 7](#7-backup-jobs-storage-plugins-envelopes-web-console--control-plane). `gft help COMMAND` works for every command, catalogued or not.

## 2. Output & Localization

- **Auto** (default): Rich tables on an interactive TTY, pure JSON when piped/redirected (`stream-download` to `stdout` emits raw binary bytes directly, and `git-lfs --lfs-mode transfer` emits Git LFS JSON-Lines with no envelope).
- `--json`: single-document JSON Schema v1 envelope, zero ANSI or spinner output. Always overrides `--format`.
- `--format plain|rich|json|auto`, `--theme cyan|violet|ocean|mono`, `--width 40..1000`, `--rows 1..100000` (default `50` in Rich tables; `--json` never truncates), `--compact`, `--no-color` / `NO_COLOR`.
- `--lang {en,vi}` (or `GFT_LANG`): localizes `error.message` and `warnings`; `error.code`, exit codes, and data keys never change.
- `gft queue` and `gft plugin` accept `--json` and print the same v1 envelope as every other command. The queue payload, including `queue_schema_version: 1`, sits under `data.result`, and `data.action` names the action; without `--json` on a terminal both print a table instead. Neither accepts `--format`, presentation flags, or `--lang`.
- The frontend commands `check`, `queue`, `profile`, `skill`, `plugin`, `commands`, and `examples` reject `--lang` and exit `2`, whether it follows the command or precedes it as the global flag. The message names the flag and `error.suggestion` carries the next step. For example, `gft check --lang en --json` returns `gft check does not accept --lang.` with `gft help check` as the suggestion. Column labels stay in English.
- A usage error is still an envelope: `ok: false`, `command: null`, `data: null`, `error.code: "INVALID_INPUT"`, exit `2`.
- Bare `gft` on an interactive terminal prints the command overview — the same groups as `gft -h` plus the quick-start footer, without the shared flag dump — and exits `0`. Piped or redirected, it stays a usage error, so a script that loses its command never reports success.
- `error.suggestion` is a fixed next step, not a repeat of the message: the code-wide hint for most failures, and a command-specific one where the generic hint would mislead (for example `gft check --execute` without a budget points at `-b/--max-bytes` and `-U/--unlimited`).

## 3. Authentication, Token Pool, Encryption & Routing

- **No raw `--token` on argv.** Supply credentials via `--token-file FILE` (`0600`), `--token-pool FILE` (`0600` multi-token file rotating automatically on HTTP `429 RATE_LIMIT` and aggregating `quota`), `--token-keyring SPEC` (`service:account` in the OS keyring; both parts are required), `GOFILE_TOKEN`, or `--token-stdin` (one ASCII line; rejected when combined with the stdin/stdout commands `stream-upload`, `stream-download`, `serve`, `tui`, `git-lfs`, and `batch -`). Only one of `--token-file`, `--token-pool`, and `--token-keyring` may be given (`INVALID_INPUT` otherwise); `--token-stdin` cannot be combined with `--token-file`, `--token-pool`, `--token-keyring`, or `GOFILE_TOKEN`, and `GOFILE_TOKEN` is read only when no explicit source is given.
- `--auth-mode {browser,quickjs,auto,api}` (default `auto`):
  - `quickjs`: embedded QuickJS sandbox (`gofile-tool[quickjs]`, `64 MiB` RAM cap, `8 MiB` script ceiling, zero browser needed); script evaluation takes ~80 ms, the first call ~210 ms including the `wt.obf.js` download, and the token is cached for up to 10 minutes per process.
  - `auto`: prefers `quickjs` when installed, falling back to `browser` (the first fallback prints one `gft-notice:` line on stderr); it never falls back to `api`, which must be selected explicitly.
  - `browser`: ephemeral sandboxed Playwright Chromium (`gofile-tool[browser]`); chosen explicitly or as the `auto` fallback when QuickJS is absent. `--browser-no-sandbox` is a dangerous opt-in for already isolated containers.
  - `api`: skips `websiteToken` generation; account/tier permissions still apply.
- `gft register --email ADDRESS`: unauthenticated request to create a standard account and send a passwordless sign-in link. It does not return/export an account token; email registration is never replayed after an ambiguous network failure.
- `--export-token FILE`: create-only (`0600` on POSIX, `--force` to overwrite). Mandatory for guest `upload`, `archive-upload`, and `stream-upload`; not valid for `register`.
- `--password-env VAR_NAME`: reads plaintext folder password from `VAR_NAME` and computes its SHA-256 hash per Gofile's protocol.
- `--key-env VAR_NAME`: reads a passphrase from `VAR_NAME` for client-side encryption (`encrypt`, `decrypt`, `archive-upload`, `archive-download`, `repo`, `envelope-encrypt`, `envelope-decrypt`).
- `--kdf {pbkdf2,argon2id}` (default `pbkdf2`), `--recipient-pubkey HEX`, `--identity-key-env VAR_NAME`: `GFTENC02` Argon2id and X25519 public-key options.
- `--sign-key-env VAR_NAME` / `--verify-pubkey HEX`: Ed25519 manifest signing and verification (`sign`, `verify-sig`, `pack-upload`, `pack-download`, `pack-inspect`, `pack-heal`, `repo`).
- `--gateway-auth-env VAR_NAME`: Bearer/Basic secret, or `ACCESS_KEY:SECRET_KEY` for the S3 gateway (`serve`).
- `--webhook-url URL` / `--webhook-secret-env VAR_NAME`: signed (HMAC-SHA256) JSON completion event.
- `--proxy URL` / `GOFILE_PROXY`: exclusive HTTP/HTTPS/SOCKS5/SOCKS5H proxy with explicit host and port.
- `--retry-guest`: also replay anonymous guest-account creation after a retryable failure (may create extra guests); email `register` is never replayed.
- `--no-tor`: hidden compatibility flag; automatic Tor management was removed, use `--proxy`.

## 4. High-Throughput Transfers, Streaming, Archives, Pack & Sync

- `-o, --out DIR_OR_FILE`: destination directory or file (default `.`).
- `-w, --workers N`: `1..1024` parallel file workers (default `4`).
- `--segments N`: `1..128` parallel HTTP `Range` segments per large file (files `>=2 MiB`, `>=1 MiB` per segment, lock-free `os.pwrite`, default `1`); `--resume-segments` persists a `.part.gftseg` bitmap to resume an interrupted segmented download.
- `--upload-workers N`: `1..256` parallel workers for `upload --recursive` (default `1`), paired with multi-core SHA-256 + MD5 pre-hashing.
- `--upload-region {auto,fastest,eu-par,na-phx,na-nyc,ap-sgp,ap-hkg,ap-tyo,ap-syd,sa-sao}`: `fastest` probes upload hosts concurrently and picks the lowest-latency endpoint.
- `--limit-rate` / `--rate`: bandwidth cap (`20MiB/s` units; `0` unlimited); `--adaptive-rate` enables AIMD congestion-aware pacing.
- `--hash-cache FILE`: SQLite `(dev, inode, size, mtime_ns)` cache for `sync`, `watch`, and `lifecycle`.
- `--strict`: fail with `UNSAFE_PATH` instead of skipping remote entries whose names are unsafe.
- `--verify` / `--no-verify`: hash verification on (default) or explicit size-only validation.
- `stream-upload` (`su`) / `stream-download` (`sd`): zero-temp-disk UNIX pipe transfers (`stdin` → Gofile and Gofile → `stdout`) with in-flight SHA-256 + MD5 verification (`--name FILENAME` required on `stream-upload`; `--file NAME` selects a file inside a multi-file share on `stream-download`).
- `archive-upload` (`au`) / `archive-download` (`ad`): deterministic directory bundling (`--archive-compression gzip|zstd|none`; `none` without encryption also publishes a `.gftidx.json` index for `archive-extract`, `zstd` needs the `[zstd]` extra) + optional `GFTENC01`/`GFTENC02` encryption (`--key-env`, `--kdf`, `--recipient-pubkey`) + `SafeTarExtractor` extraction (`--overwrite` opt-in).
- `pack-upload` (`pu`) / `pack-download` (`pd`): zero-temp-disk `_SliceStream` chunking (`--chunk-size`, default `64MiB`, `ceil(size / chunk-size)` parts with no part-count cap; with parity the chunk size is raised so that there are at most `128` data shards), `--parity-shards 0..64` Reed-Solomon GF(2^8) parity, Merkle/SHA-256 manifest, and `--direct-unpack` zero-staging reconstruction. The `pack-upload` JSON result carries a `compression` block — `{enabled, parts_compressed, parts_total, wire_bytes, plain_bytes}` — so scripts can see what `--compression auto` actually saved (`wire_bytes == plain_bytes` with `parts_compressed: 0` when nothing compressed or when `--compression off`). Each completed part is journaled under the state dir, so a re-run of the same source verifies and skips the parts already on the server (reusing the pack folder) instead of re-uploading them; `--no-resume` forces a fresh full upload. The JSON result also carries `resumed_parts` (parts reused from the journal); plain and Rich output print `resumed: N/M parts skipped` when it is positive, and on POSIX the journal file is `0600` with a `0700` state directory (best-effort, re-tightened on every append).
- `sync`: incremental `(size, md5)` directory synchronization supporting push (default), `--pull`, `--mirror --yes` (deletes remote orphans), and `--bidirectional` (two-way merge). A push re-uploads a changed file and then removes the superseded remote copy, so every local path maps to one remote object; a pull that meets several remote objects with one path downloads the newest and warns about the older ones.
- `batch FILE_OR_DASH`: UTF-8 target list or `-` (`stdin`), up to `1,000,000` targets and `8,192` chars/line.
- `queue` (`q`): `add`, `list`, `status`, `run`, `drain --jobs 1..128`, `cancel` across up to `1,000,000` persistent jobs.
- `check` (`ck`): disposable verification downloads across `1..256` jobs × `1..1024` workers (`<=4096` combined).

## 5. Ten-Million-File Upload Journals & Reconciliation

```bash
gft up ./photos --recursive --dry-run --include '*.jpg' --max-files 500000 --json
gft up ./photos --recursive --folder-id FOLDER_ID --job-dir ./photos.job --journal-backend sqlite --upload-workers 32 --auth-mode quickjs --token-file ./owner.token --json
gft job-status --job-dir ./photos.job --summary --json
gft job-reconcile --job-dir ./photos.job --apply --auth-mode quickjs --token-file ./owner.token --json
```

- `plan_upload` and `upload_tree` scan up to **`10,000,000` files** and depth **`1024`**, and `select_files` filters up to `10,000,000` metadata entries; when a selection filter (`--include`, `--exclude`, `--min-size`, `--max-size`) empties a directory, `plan_upload` prunes it and keeps directories that were empty in the source.
- `--journal-backend {json,sqlite}`: `json` (`state.part.json`, `<=512 MiB`) or `sqlite` (`state.sqlite3`, O(1) incremental WAL transactions).
- `job-status`: decodes the whole snapshot (`directories`, `files`, `inflight`); `--summary` reports `directory_count`, `file_count`, per-state counts (`states`), and `inflight` without materialising a file row (the SQLite backend answers with aggregate queries).
- `job-reconcile` (`reconcile`): resolves uncertain `inflight` records against remote folder metadata (`<=1,000,000` pages) and writes a timestamped backup before `--apply`.
- `history`: opens every `state.sqlite3` (SQLite `mode=ro`) and `state.part.json` below `--root` (default `.`, depth `4`, vendor directories and symlinks skipped) and returns the rows whose `size`/`sha256`/`md5` match, newest journal first. Passing `FILE` hashes that file once and queries with its size and both digests, so the usual question — "did I already upload this?" — needs no digest plumbing. Journals that are corrupt, locked, or foreign are reported under `journals_skipped` with a reason instead of failing the query.

## 6. Inspection, Deduplication, Cloud Clone, Owner Management & Skill

| Command | Summary & Required Flags |
|---|---|
| `info` (`i`, `ls`) | Single metadata page (`--page`, `--page-size 1..1000`, `--sort-field`, `--sort-direction`, `--content-filter`, `--max-depth 1..16`) |
| `tree` / `links` | Recursive file list or structured direct URLs (`<=1,000,000` pages) |
| `quota` | Storage usage + sliding 30-day `ipTraffic` (`--token-file` or `--token-pool`) |
| `dedup` (`dd`) | Audit (`--recursive`, `--same-name`) or prune (`--apply --yes`) duplicate files by `(size, md5)` |
| `clone` (`cl`) | Zero-bandwidth server-side copy from share URL/code or UUID into `--destination FOLDER_ID` |
| `mkdir` / `rename` / `set` | Create folder, rename, or update `name`, `public`, `password`, `expiry` (`--yes`; optional Premium `--delete-after-expiry`), `tags`, `description`, `modTime` (`--value`, or `--value-file` for a JSON value) |
| `copy` / `move` / `import` / `search` | Owner content operations (`search` supports `--query`, `--created-after`, `--created-before`); the current public API reference marks these endpoints Premium-gated. The client does not bypass the gate; the service response is authoritative. No live Premium entitlement test is claimed by this audit. |
| `public` / `delete` (`rm`) | Change the selected content's public attribute (`--private` sets it false) or delete comma-separated IDs (`--yes`); actual read access is service-controlled and should be verified with a separate reader before relying on privacy. |
| `direct-link` / `update-link` / `delete-link` | Create/update/delete Premium direct links (`delete-link` requires `--yes`; `auth` redacted in output) |
| `encrypt` (`enc`) / `decrypt` (`dec`) | Local streaming `GFTENC01`/`GFTENC02` encryption/decryption (`--key-env`, `--kdf`, `--recipient-pubkey`, `--identity-key-env`, `--encrypt-filenames`) |
| `clean-locks` | Sweep idle runtime/legacy lockfiles |
| `cleanup` | Preview or remove orphaned `gft-download-check-*` temp directories (`--older-than`, default `24h`) **and** stale `pack-upload` resume journals in `$XDG_STATE_HOME/gofile-tool` (`--resume-older-than`, default `30d`); the telemetry `journal.jsonl`, lock files and symlinks are never touched, and deletion requires `--apply` |
| `history` | Read-only join over every job journal under `--root`: which job uploaded (size, digest) and what its remote content id is (`FILE` hashes one local file; `--size`, `--sha256`, `--md5` query explicitly; `--limit` caps matches; `--export FILE` writes the matches as JSON Lines to a create-only file — an existing path is a `COLLISION`, a symlink is refused, and `data.export` reports the file, byte count, and line count) |
| `state` | Read-only inventory of the local state a run would touch: upload job journals (`--job-dir`), the persistent download queue (`--queue-dir`, listed only when named), lock directories (`--lock-dir`), the blob cache (`--cache-dir`), the profiles file, the plugin allowlist, and the policy file — each with existence, entry count, bytes, newest modification time, and skipped-symlink count; it opens no client, reads no token, and creates nothing, so it is safe on a machine that has never logged in (`MAX_ENTRIES` bounds the walk, and a capped walk is reported as truncated instead of silently short) |
| `repo` (`rp`) | FastCDC content-defined deduplicated backup repository (`--repo-action init\|backup\|snapshots\|restore\|check` (default `snapshots`), `FOLDER_ID` target or `--folder-id`, `--tag`, `--snapshot-id latest`, `--prune --yes`, `--sign-key-env`, `--verify-pubkey`); `init` creates an encrypted repository when `--key-env` is given, and an encrypted repository then requires `--key-env` for `backup`, `snapshots`, `restore`, and `check` (`AUTH_REQUIRED` otherwise) |
| `pack-inspect` (`pi`) | Inspect remote `.gftpack.json` manifest and optional `--verify-pubkey` without downloading parts |
| `pack-heal` | Repair a remote `.gftpack` by re-uploading the shards the manifest lists but the folders lack: `--source local --source-file FILE` re-slices the intact original, `--source parity` reconstructs from Reed-Solomon parity (`auto` prefers the file), `--dry-run` prints the plan, `--yes` is required, and the post-heal presence check (`--no-verify` to skip) exits `5` when shards are still missing |
| `archive-extract` (`ae`) | Extract one `--member PATH` from the folder holding an indexed `.tar` and its `.gftidx.json` via HTTP `Range` (a seekable `.tar.zst` index is built by the SDK with `with_index=True`; the CLI publishes the index only with `--archive-compression none`) |
| `serve` (`sv`) | Local gateway (`--protocol http\|webdav\|s3`, `--bind-host 127.0.0.1`, `--port` (`0` = ephemeral), `--bucket` (default `gofile`), `--gateway-auth-env`, `--key-env` / `--identity-key-env` for encrypted content, `--serve-requests N` (`0` continuous, `-1` bind test)); `--bind-test` is the readable spelling of `--serve-requests -1`: bind, report the endpoint, exit |
| `lifecycle` (`lc`) | `--lifecycle-action audit\|keepalive\|heal` (`--warn-days`, `--extend-days`; `keepalive` requires `--yes`) |
| `watch` (`wt`) | Poll local directory and incrementally push changes (`--folder-id`, `--watch-interval`, `--max-cycles` (`0` continuous), `--hash-cache`) |
| `git-lfs` | `--lfs-mode config\|transfer` standalone Git LFS custom transfer agent |
| `keygen` (`kg`) / `sign` / `verify-sig` | Generate `x25519` / `ed25519` keys (`--key-type`), sign manifests (`--sign-key-env`), and verify (`--verify-pubkey`) |
| `tui` | Dual-pane Rich terminal explorer & quota dashboard (`--once` or interactive TTY) |
| `skill` (`sk`) | `show`, `path`, `list` (size + SHA-256 per bundled file), `check`, `install -o DIR [--force]` for the bundled official Agent Skill |
| `plugin` | `install FILE` (pin SHA-256 into `$XDG_CONFIG_HOME/gofile-tool/gft.plugins.allow.json`), `list` (built-ins, entry points, allowlist pin status), `verify` (re-hash every pin; `missing`/`mismatch` fail closed and tampered files never load) |
| `verify` / `schema` / `completion` | Local SHA-256 check (`--sha256 HEX`), JSON Schema v1 output, and `bash`/`zsh`/`fish`/`powershell` completions |
| `version` | Build metadata with no network access: package and distribution version (plus `distribution_metadata_stale` when the installed metadata disagrees), Python implementation and version, platform, executable, package path, entry points, and which optional extras (`quickjs`, `crypto`, `mcp`) are importable |
| `env` | The resolved configuration a run would use: credential **source** (never the value), policy/profiles/plugin-allowlist/cache paths with existence, XDG roots, proxy reduced to `scheme://host:port`, active language, policy-bypass and `NO_COLOR` state, and which `GOFILE_*`/`GFT_*`/proxy variables are set; `--diff FILE` (or a bundle directory) compares the current configuration with a previous `support-bundle` `environment.json` and reports `changed`/`added`/`removed` dotted keys with `identical` and `differences` |
| `support-bundle` | `-o DIR` writes `version.json`, `environment.json`, and a `manifest.json` carrying each file's byte length and SHA-256; credential bytes, file contents and remote metadata are excluded, a symlinked destination is refused (`UNSAFE_PATH`), and a non-directory destination is a `COLLISION` |
| `mcp` | Run the bundled MCP server from the main executable; every argument is passed to it unchanged, so `gft mcp --allow-network --read-root DIR` behaves exactly like `gft-mcp` with the same flags. `gft help mcp` renders the server's own option surface. `gft mcp --list-tools` prints the tools, resources, templates, and prompts that the current policy would publish as JSON, without starting a transport |
| `link-info` | Describe a share URL or content code offline — kind, extracted code, canonical `https://gofile.io/d/CODE`, host, trailing segments — so a caller validates the input before spending a request; any other host, scheme, or shape is `INVALID_INPUT` |
| `update-check` | One fixed HTTPS request to `https://pypi.org/pypi/gofile-tool/json` (redirects refused, no token, response body never echoed) reporting `current`, `latest`, `update_available`, and the upgrade command |

## 7. Backup Jobs, Storage Plugins, Envelopes, Web Console & Control Plane

These commands are implemented by the CLI parser but are not listed by `gft commands`. They are local-first: only `backup-run`, `backup-drill`, and `schedule` construct a Gofile client.

| Command | Alias | Purpose | Key arguments |
|---|---|---|---|
| `backup-run` | `bj` | Run one declarative backup job against an owned folder | `JOB_SPEC` (`.json`, or `.toml` on Python 3.11+ / with `tomli`) |
| `backup-drill` | `bd` | Restore the latest backup into an isolated directory and compare every file by SHA-256 | `JOB_SPEC`, `-o/--out WORK_DIRECTORY` (required) |
| `schedule` | `sch` | Run a backup job on its interval, once or for bounded cycles | `JOB_SPEC` with `schedule`, `--once`, `--max-cycles N` (`0` continuous), `--watch-interval` poll seconds |
| `schedule-recipe` | — | Render verified systemd/launchd/Windows schedule units for a recurring command (`doctor`, `queue-drain`, `sync-mirror`); keeps no state | `RECIPE`, `--platform`, `--every DURATION`, `--at HH:MM`, `--unit-name`, `--folder-id` + `--local-dir` (sync-mirror) |
| `daemon` | — | Long-lived loop over a `.json`/`.toml` job list: run due commands as subprocesses, journal every run to `$XDG_STATE_HOME/gofile-tool/daemon/journal.jsonl`, stop cleanly on SIGTERM; no process management | `run\|status`, `--config-file FILE` (run), `--once` (single pass) |
| `plugin-list` | — | List storage plugins and the semver plugin API version (offline) | `--json` |
| `controlplane-user-add` | — | Create an RBAC principal and print its one-time token | `SUBJECT`, `--role viewer\|operator\|admin`, `--audit-log FILE` (default `.gft-controlplane-audit.jsonl`) |
| `audit-verify` | — | Verify the hash chain of a control-plane audit JSONL file (fails with `INTEGRITY_ERROR` when broken) | `AUDIT_JSONL` |
| `envelope-encrypt` | `encm` | Encrypt one file into a multi-recipient `GFTENC03` envelope | `INPUT_FILE`, `-o OUTPUT_FILE` (default `<input>.gftenc03`), `--key-env`, repeatable `--passphrase-env`, repeatable `--recipient HEX`, `--recipient-pubkey HEX`, `--kdf` |
| `envelope-decrypt` | `decm` | Decrypt one `GFTENC03` envelope | `INPUT_FILE`, `-o OUTPUT_FILE` (default `<input>.plain`), `--key-env` or `--identity-key-env` |
| `webui` | `ui` | Run the local read-only web console with a per-process access token: `/` is a public shell, every `/api/*` response needs the token header, and `--root` selects the journal tree the dashboard reads | `--bind-host` (default `127.0.0.1`), `--port` (`0` ephemeral), `--root` (default `.`), `--once`, `--allow-remote` |

### 7.1. Backup Job Specification

A job file describes *what* to protect; credentials stay in the token/keyring/environment mechanisms and are never stored in the spec. Unknown fields are rejected with `SCHEMA_ERROR`.

| Field | Type | Default | Notes |
|---|---|---|---|
| `name` | string | — | Required; also the remote prefix and the scheduler key. |
| `source` | string | — | Required; relative paths resolve against the spec's directory. |
| `folder_id` | string | — | Required; owned destination folder. |
| `compression` | string | `gz` | `gz`, `zst`, `xz`, or `none`. |
| `schedule` | string | — | Interval `30s`, `5m`, `2h`, `1d`, or a positive integer of seconds; required by `schedule`. |
| `include` / `exclude` | string | — | Selection patterns. |
| `min_size` / `max_size` | integer | `0` / unset | Bytes; `max_size` must be `>= min_size`. |
| `max_files` | integer | `1,000,000` | `1..10,000,000`. |
| `retention` | integer | `0` | `0..10,000`; `0` keeps every version. |
| `verify` | boolean | `true` | Hash verification of the uploaded archive. |
| `storage` | string | `gofile` | `gofile` or a registered storage plugin name. |
| `storage_options` | object | `{}` | Data-only options; `client`, `session`, and `sftp_client` are reserved for programmatic use. |

`backup-drill` returns `ok`, `job`, `restore`, `expected_files`, `restored_files`, `missing`, `extra`, and `mismatched`; it never overwrites the source directory.

### 7.2. Storage Plugins, Control Plane & Web Console

- **Storage plugins** implement `upload(source, key)`, `download(key, destination)`, `list(prefix)`, `delete(key)`, and `exists(key)`. Built-ins are `local`, `s3`, `sftp`, and `webdav`. Third-party plugins register a `PluginManifest` through the `gofile_tool.plugins` entry-point group (declared in `pyproject.toml` with the four built-ins) or as a hash-pinned local file via `gft plugin install`; the registry is semver-gated (`PLUGIN_API_VERSION` `1.0.0`: same major, plugin minor not newer), honours an optional `requires_api` minimum (same major, host minor/patch ≥ required), and fails closed with `SCHEMA_ERROR` on a malformed entry point or allowlist.
- **Control plane** roles are `viewer` (`read:jobs`, `read:audit`, `read:metrics`), `operator` (plus `run:backup`, `run:restore`, `write:jobs`), and `admin` (plus `manage:users`, `manage:tokens`). Principals live in a `0600` JSON store next to the audit log and keep only the SHA-256 digest of the token; a principal whose audit record cannot be written is rolled back. Audit records are hash-chained JSON Lines.
- **Web console** serves `/`, `/static/app.js`, `/static/app.css`, and `/api/health`. The health endpoint requires the `X-GFT-Token` header (never a query string) and answers `401 {"ok": false, "error": "AUTH_REQUIRED"}` otherwise; unknown paths answer `404 {"ok": false, "error": "NOT_FOUND"}`. The token comes from `GFT_WEB_TOKEN` (at least `32` characters with at least `12` distinct characters) or is generated per process. `--allow-remote` permits exactly one non-loopback address behind a TLS reverse proxy; wildcard binds are always refused.

```bash
gft plugin-list --json
gft controlplane-user-add alice --role operator --audit-log ./audit.jsonl --json
gft audit-verify ./audit.jsonl --json
gft envelope-encrypt ./report.pdf -o ./report.pdf.gftenc03 --passphrase-env GFT_KEY --json
gft webui --once --json
```

## 8. Timeouts, Retries & Complete Option Catalog

- `--timeout N` (`-t`): per-HTTP-request timeout (default `30s`).
- `--deadline N`: hard process-tree supervisor budget (`7200s` for transfer commands; `300s` otherwise). On deadline expiry, the supervisor attempts to terminate the worker process tree; inspect remote state before re-running mutations.
- `--retries N` (`-r`): `0..100` (default `2`), applied to idempotent GET requests and to uploads rejected with HTTP `429`/`5xx` or never sent, with exponential backoff/jitter and `Retry-After` handling; an upload whose completion is unknown and other content mutations are not replayed, and guest-account creation is replayed only with `--retry-guest`.
- See the [auto-generated CLI option catalog](cli-options.md) for every parser flag, choice, and default in `0.2.8`.

- **Operational limits (hard caps):** `--workers` 1..1024 (default `4`) and `--upload-workers` 1..256 (default `1`); `--download-workers` 1..1024 with `--download-segments` 1..128; durable jobs and planning scan at most `10,000,000` files per job or link (`--max-files` default `10_000_000`, depth `1024`); MCP `--max-plan-files` 1..10,000,000 (default `1000`) and at most 12 advertised tools per run. While `--limit-rate` is active, streams read 64 KiB per pacing slot so bursts stay bounded to one slot.

## 9. Environment Variables & Secret Inputs

| Variable | Used by | Effect |
|---|---|---|
| `GOFILE_TOKEN` | every command, SDK, `gft queue`, `gft-mcp` | Account token when no `--token-file`, `--token-pool`, `--token-keyring`, or `--token-stdin` is given. |
| `GOFILE_PROXY` | transport | Proxy URL when `--proxy` is absent; scheme, host, and port are required. |
| `GOFILE_PROXY_PREFIX` | transport | Explicit HTTPS reverse-proxy prefix; the trusted proxy receives full Gofile URLs and authorization headers. |
| `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` | Requests transport | Optional readable CA-bundle file; TLS verification stays enabled. The `browser` token provider does not support a custom bundle. |
| `GFT_LANG` | CLI, SDK | Message language (`en`, `vi`) when `--lang` is absent. |
| `NO_COLOR` | CLI output | Disables ANSI color; JSON is unchanged. |
| `GOFILE_PASSWORD` | `gft-mcp` | Folder password for every remote MCP tool. |
| `GFT_WEB_TOKEN` | `gft webui` | Web console access token; a random per-process token is used when unset. |

Every secret other than the token is passed by **variable name**: `--password-env`, `--key-env`, `--identity-key-env`, `--sign-key-env`, `--gateway-auth-env`, `--webhook-secret-env`, and the repeatable `--passphrase-env`. The documentation uses `GFT_KEY` and `GFT_SIGN_KEY` as example names only; the runtime never reads those names by itself.

## 10. Error Codes & Exit Codes

| Exit | Codes |
|---:|---|
| `0` | *(success)* |
| `2` | `INVALID_INPUT`, `UNSAFE_PATH`, `COLLISION` |
| `3` | `AUTH_REQUIRED`, `ACCESS_DENIED`, `NOT_FOUND`, `PREMIUM_REQUIRED`, `PASSWORD_REQUIRED`, `CONTENT_EXPIRED`, `CONTENT_FROZEN` |
| `4` | `NETWORK_ERROR`, `RATE_LIMIT`, `DEADLINE`, `BUSY` |
| `5` | `PARTIAL_FAILURE`, `INTEGRITY_ERROR` |
| `6` | `SCHEMA_ERROR`, `API_ERROR`, `FILESYSTEM_ERROR`, `WORKER_ERROR`, `INTERNAL_ERROR`, `WEBSITE_TOKEN_UNAVAILABLE`, `LIMIT_EXCEEDED`, `BUDGET_EXCEEDED`, `INSUFFICIENT_SPACE`, `RESULT_TOO_LARGE`, `APPROVAL_REQUIRED`, and any unrecognized code |
| `130` | `CANCELLED` |

The [automation contract](automation-contract.md) documents every code, the response-to-code mapping, the `api_status` allowlist, and the `retryable` semantics.
