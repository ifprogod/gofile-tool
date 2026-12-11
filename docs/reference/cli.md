# CLI reference (`0.2.3`)

![Actual Rich-rendered sample output](../assets/cli-preview.svg)

`gft COMMAND [TARGET] [OPTIONS]` (`gofile-tool` and `gf` are full aliases). Use `gft help COMMAND` or `gft COMMAND --help` for focused command syntax, required flags, and examples, or `gft commands` / `gft examples` for offline discovery.

## 1. Output & Localization

- **Auto** (default): Rich tables on an interactive TTY, pure JSON when piped/redirected (`stream-download` to `stdout` emits raw binary bytes directly).
- `--json`: single-document JSON Schema v1 envelope, zero ANSI or spinner output. Always overrides `--format`.
- `--format plain|rich|json|auto`, `--theme cyan|violet|ocean|mono`, `--width 40..1000`, `--rows 1..100000` (default `50` in Rich tables; `--json` never truncates), `--compact`, `--no-color` / `NO_COLOR`.
- `--lang {en,vi}` (or `GFT_LANG`): localizes `error.message` and `warnings`; `error.code`, exit codes, and data keys never change.

## 2. Authentication, Token Pool, Encryption & Routing

- **No raw `--token` on argv.** Supply credentials via `--token-file FILE` (`0600`), `--token-pool FILE` (`0600` multi-token file rotating automatically on HTTP `429 RATE_LIMIT` and aggregating `quota`), `GOFILE_TOKEN`, or `--token-stdin` (one ASCII line; rejected when combined with stdin-reading commands `stream-upload` and `batch -`).
- `--auth-mode {browser,quickjs,auto,api}`:
  - `quickjs`: ~80 ms embedded QuickJS sandbox (`gofile-tool[quickjs]`, `64 MiB` RAM cap, `8 MiB` script ceiling, zero browser needed).
  - `auto`: prefers `quickjs` when installed, falling back to `browser` then `api`.
  - `browser`: ephemeral sandboxed Playwright Chromium (`gofile-tool[browser]`, default for backward compatibility).
  - `api`: skips `websiteToken` generation; account/tier permissions still apply.
- `--export-token FILE`: create-only (`0600` on POSIX, `--force` to overwrite). Mandatory for guest `upload`, `archive-upload`, and `stream-upload`.
- `--password-env VAR_NAME`: reads plaintext folder password from `VAR_NAME` and computes its SHA-256 hash per Gofile's protocol.
- `--key-env VAR_NAME`: reads passphrase from `VAR_NAME` for client-side `GFTENC01` AES-256-GCM encryption (`encrypt`, `decrypt`, `archive-upload`, `archive-download`).
- `--proxy URL` / `GOFILE_PROXY`: exclusive HTTP/HTTPS/SOCKS5/SOCKS5H proxy with explicit host and port.

## 3. High-Throughput Transfers, Streaming, Archives, Pack & Sync

- `-o, --out DIR_OR_FILE`: destination directory or file (default `.`).
- `-w, --workers N`: `1..1024` parallel file workers (default `4`).
- `--segments N`: `1..128` parallel HTTP `Range` segments per large file (`>=1 MiB` per segment, lock-free `os.pwrite`, default `1`).
- `--upload-workers N`: `1..256` parallel workers for `upload --recursive` (default `1`), paired with multi-core SHA-256 + MD5 pre-hashing.
- `--upload-region {auto,fastest,eu-par,na-phx,na-nyc,ap-sgp,ap-hkg,ap-tyo,ap-syd,sa-sao}`: `fastest` probes upload hosts concurrently and picks the lowest-latency endpoint.
- `stream-upload` (`su`) / `stream-download` (`sd`): zero-temp-disk UNIX pipe transfers (`stdin` → Gofile and Gofile → `stdout`) with in-flight SHA-256 + MD5 verification (`--name FILENAME` required on `stream-upload`; `--file NAME` selects a file inside a multi-file share on `stream-download`).
- `archive-upload` (`au`) / `archive-download` (`ad`): deterministic `.tar.gz` directory bundling + optional `GFTENC01` encryption (`--key-env`) + `SafeTarExtractor` extraction (`--overwrite` opt-in).
- `pack-upload` (`pu`) / `pack-download` (`pd`): zero-temp-disk `_SliceStream` chunking (`--chunk-size`, default `64MiB`, up to `1,000,000` parts) + `.gftpack.json` full-file SHA-256 verification.
- `sync`: incremental `(size, md5)` directory synchronization supporting push (default), `--pull`, `--mirror --yes` (deletes remote orphans), and `--bidirectional` (two-way merge). A push re-uploads a changed file and then removes the superseded remote copy, so every local path maps to one remote object; a pull that meets several remote objects with one path downloads the newest and warns about the older ones.
- `batch FILE_OR_DASH`: UTF-8 target list or `-` (`stdin`), up to `1,000,000` targets and `8,192` chars/line.
- `queue` (`q`): `add`, `list`, `status`, `run`, `drain --jobs 1..128`, `cancel` across up to `1,000,000` persistent jobs.
- `check` (`ck`): disposable verification downloads across `1..256` jobs × `1..1024` workers (`<=4096` combined).

## 4. Ten-Million-File Upload Journals & Reconciliation

```bash
gft up ./photos --recursive --dry-run --include '*.jpg' --max-files 500000 --json
gft up ./photos --recursive --folder-id FOLDER_ID --job-dir ./photos.job --journal-backend sqlite --upload-workers 32 --auth-mode quickjs --token-file ./owner.token --json
gft job-reconcile --job-dir ./photos.job --apply --auth-mode quickjs --token-file ./owner.token --json
```

- `plan_upload` / `select_files` / `upload_tree` support up to **`10,000,000` files** and depth **`1024`**; `plan_upload --include` prunes directories containing zero matching files.
- `--journal-backend {json,sqlite}`: `json` (`state.part.json`, `<=512 MiB`) or `sqlite` (`state.sqlite3`, O(1) incremental WAL transactions).
- `job-reconcile` (`reconcile`): resolves uncertain `inflight` records against remote folder metadata (`<=1,000,000` pages) and writes a timestamped backup before `--apply`.

## 5. Inspection, Deduplication, Cloud Clone, Owner Management & Skill

| Command | Summary & Required Flags |
|---|---|
| `info` (`i`, `ls`) | Single metadata page (`--page`, `--page-size 1..1000`, `--sort-field`, `--sort-direction`, `--content-filter`, `--max-depth 1..1024`) |
| `tree` / `links` | Recursive file list or structured direct URLs (`<=1,000,000` pages) |
| `quota` | Storage usage + sliding 30-day `ipTraffic` (`--token-file` or `--token-pool`) |
| `dedup` (`dd`) | Audit (`--recursive`, `--same-name`) or prune (`--apply --yes`) duplicate files by `(size, md5)` |
| `clone` (`cl`) | Zero-bandwidth server-side copy from share URL/code or UUID into `--destination FOLDER_ID` |
| `mkdir` / `rename` / `set` | Create folder, rename, or update `name`, `public`, `password`, `expiry` (`--yes`), `tags`, `description`, `modTime` |
| `copy` / `move` / `import` / `search` | Owner content operations (`search` supports `--query`, `--created-after`, `--created-before`); `move` (`PUT /contents/move`) requires Premium on gofile.io — guests get `error-notPremium` → `ACCESS_DENIED` |
| `public` / `delete` (`rm`) | Publish owned content (`--private` makes it private again) or delete comma-separated IDs (`--yes`) |
| `direct-link` / `update-link` / `delete-link` | Create/update/delete (`--yes`) Premium direct links (`auth` redacted in output) |
| `encrypt` (`enc`) / `decrypt` (`dec`) | Local streaming `GFTENC01` AES-256-GCM encryption/decryption (`--key-env`) |
| `clean-locks` | Sweep idle runtime/legacy lockfiles |
| `repo` (`rp`) | FastCDC deduplicated backup repository (`--repo-action init\|backup\|snapshots\|restore\|check`, `--folder-id`, `--prune --yes`); an encrypted repository encrypts snapshot metadata and requires `--key-env` for every action |
| `pack-inspect` (`pi`) | Inspect remote `.gftpack.json` manifest and optional `--verify-pubkey` without downloading parts |
| `archive-extract` (`ae`) | Extract one `--member PATH` from a remote indexed `.tar` / seekable `.tar.zst` + `.gftidx.json` via HTTP `Range` |
| `serve` (`sv`) | Local gateway (`--protocol http\|webdav\|s3`, `--bind-host 127.0.0.1`, `--port`, `--gateway-auth-env`) |
| `lifecycle` (`lc`) | `--lifecycle-action audit\|keepalive\|heal` (`keepalive` requires `--yes`) |
| `watch` (`wt`) | Poll local directory and incrementally push changes (`--folder-id`, `--watch-interval`, `--max-cycles`, `--hash-cache`) |
| `git-lfs` | `--lfs-mode config\|transfer` standalone Git LFS custom transfer agent |
| `keygen` (`kg`) / `sign` / `verify-sig` | Generate `x25519` / `ed25519` keys, sign manifests (`--sign-key-env`), and verify (`--verify-pubkey`) |
| `tui` | Dual-pane Rich terminal explorer & quota dashboard (`--once` or interactive TTY) |
| `skill` (`sk`) | `show`, `path`, `check`, `install -o DIR [--force]` for the bundled official Agent Skill |
| `verify` / `schema` / `completion` | Local SHA-256 check, JSON Schema v1 output, and `bash`/`zsh`/`fish` completions |

## 6. Timeouts, Retries & Complete Option Catalog

- `--timeout N` (`-t`): per-HTTP-request timeout (default `30s`).
- `--deadline N`: hard process-tree supervisor budget (`7200s` for transfer commands; `300s` otherwise). On deadline expiry, the supervisor attempts to terminate the worker process tree; inspect remote state before re-running mutations.
- `--retries N` (`-r`): `0..100` (default `2`), applied to idempotent GET requests with exponential backoff/jitter and `Retry-After` handling; guest-account creation and content mutations are never automatically replayed.
- See the [auto-generated CLI option catalog](cli-options.md) for every parser flag, choice, and default in `0.2.3`.
