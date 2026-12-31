# Offline operations, SQLite/JSON upload journals, and persistent download queue (`0.2.8`)

[CLI reference](../reference/cli.md) · [Automation contract](../reference/automation-contract.md) · [Runtime limits](../reference/limits.md).

## 1. Offline doctor and diagnostic bundle

```bash
# Offline preflight check: zero network calls, zero token reads, zero browser launches.
gft doctor --local --json
# Export a create-only, 0600 private JSON diagnostic bundle on POSIX.
gft doctor --local --out ./diagnostics --diagnostic-file diagnostic.json --json
# Live check using the embedded QuickJS website-token sandbox (~210 ms for the first token in a
# process, ~80 ms after that):
gft doctor --auth-mode quickjs --json
# Probe the fixed HTTPS endpoints without creating an account (exit 4 when --network-strict fails):
gft doctor --network-only --network-strict --timeout 10 --json
```

`doctor --local` never creates a network client, reads token files, mints guest accounts,
launches browsers, contacts remote endpoints, or emits telemetry. The report is built from a
strict allowlist of local facts rather than redacted logs: `diagnostic_version`, a random
`diagnostic_id`, `version`, `python`, `platform`, `filesystem_guard`
(`posix-dirfd-nofollow` or `portable-private-directory`), the presence of the `playwright`,
`quickjs`, `cryptography`, and `mcp` extras, `proxy_configured`, three advisory checks, and the
`advisory`, `network_access: false`, `credential_access: false`, `telemetry: false` flags.
Proxy strings, tokens, environment variables, hostnames, raw user paths, and exception bodies
are never exported.

- The checks are `PLATFORM_SUPPORT` (is this platform one the runtime supports — `ok` on Linux
  and macOS, a warning elsewhere because the write path still needs POSIX descriptors,
  issue #94), `OUTPUT_DIRECTORY` (is `--out` an existing writable directory; no write
  probe), `PROXY_CONFIGURATION` (does `--proxy` parse as `http`, `https`, `socks5`, or `socks5h`
  with a valid host and port; no connection), `BROWSER_SANDBOX` (warns when
  `--browser-no-sandbox` was passed), `TOKEN_PROVIDER` (does the embedded QuickJS engine import and
  evaluate, so a website token can be minted without a browser), and `RCLONE` (is `rclone` on
  `PATH` for `gft serve --mount DIR`; the check looks the binary up and reports presence, it never
  runs it). They are labels, not error codes.
- `--local` rejects a non-`doctor` command, a target, `--network-only`, `--export-token`,
  `--token-file`, `--token-stdin`, and `--password-env` with `INVALID_INPUT`; environment
  credentials are ignored. `--diagnostic-file` requires `--local`.
- A relative `--diagnostic-file` name is created inside `--out`; the file is create-only, so an
  existing bundle is a `COLLISION`. The `OUTPUT_DIRECTORY` check then describes the directory
  the bundle is written to.

## 2. Ten-million-file upload journals (`json` & `sqlite`) and `job-reconcile`

```bash
# High-scale recursive upload using O(1) SQLite WAL journaling and 32 parallel workers:
gft upload ./dataset --recursive --folder-id FOLDER_ID \
  --job-dir ./upload.job --journal-backend sqlite --upload-workers 32 \
  --auth-mode quickjs --token-file ./owner.token --json

# Inspect journal progress offline (auto-detects state.part.json or state.sqlite3):
gft job-status --job-dir ./upload.job --json
gft job-status --job-dir ./upload.job --summary --json   # counts only, constant memory

# Ask which job already uploaded a given file, and what its remote id is (read-only):
gft history ./dataset/part-0001.parquet --root . --json

# Reconcile uncertain inflight records after a crash/power loss before resuming:
gft job-reconcile --job-dir ./upload.job --apply --auth-mode quickjs --token-file ./owner.token --json
gft upload ./dataset --recursive --folder-id FOLDER_ID \
  --job-dir ./upload.job --journal-backend sqlite --resume --reconcile \
  --auth-mode quickjs --token-file ./owner.token --json
```

### 2.1. Journal backends and ceilings (`0.2.8`)

| Property | `json` backend (`state.part.json`) | `sqlite` backend (`state.sqlite3`) |
|---|---|---|
| Maximum files per job | `10,000,000` | `10,000,000` |
| Checkpoint complexity | Full atomic rewrite (`<= 512 MiB`) | **O(1) incremental SQLite WAL transaction** |
| Parallel `--upload-workers` | `1..256` (thread-safe lock) | **`1..256` (recommended for `>10,000` files)** |
| Local pre-hashing | Multi-core SHA-256 + MD5 pool | Multi-core SHA-256 + MD5 pool |
| Crash `inflight` guard | Halts replay until reconciled | Halts replay until reconciled |
| `gft job-status` result | Decoded v1 snapshot (`directories`, `files`, `inflight`) | `{version, backend: "sqlite", binding, directories, files, inflight}` read through a read-only URI |
| `gft job-status --summary` result | `{version, backend, summary: true, binding, directory_count, file_count, states, inflight}` (the capped snapshot is decoded, then counted) | The same keys, answered from aggregate queries without reading a file row |

### 2.2. Job binding and resume rules

- Every journal stores a `binding`: the SHA-256 of the source path, destination, plan, account
  token digest, and per-file hashes. `--resume` with a changed source, content, account, or
  destination fails with `INVALID_INPUT`; an invalid directory or file ledger fails the same way.
- Without `--resume`, an existing journal is a `COLLISION`; choose a new `--job-dir`.
- A non-null `inflight` record blocks `--resume` with `PARTIAL_FAILURE`
  (“Uncertain mutation requires manual reconciliation (or `--reconcile`); no replay”), so an
  interrupted mutation is never blindly replayed.

### 2.3. What `job-reconcile` does

`gft job-reconcile` (alias `reconcile`) needs an owner token and lists each parent folder in
pages of `1000` (up to `1,000,000` pages; it stops on `hasNextPage: false`, no new ids, or a
short page). For every `inflight` entry it records one action:

| `kind` | Remote evidence | `resolution` | Effect of `--apply` |
|---|---|---|---|
| `upload` | exactly one file with the same `name`, `size`, and `md5` | `confirmed_done` | file state becomes `done` with the remote id |
| `upload` | no match | `absent_reset_pending` | file state returns to `pending` and the id is dropped |
| `upload` | more than one match | — | `PARTIAL_FAILURE` (“Ambiguous remote state”) |
| `mkdir` | exactly one folder with the same name | `confirmed_folder` | directory id is recorded |
| `mkdir` | no match | `absent_folder` | directory entry is cleared |

A parent directory without a recorded remote id is `PARTIAL_FAILURE`; a malformed record is
`INVALID_INPUT`; a journal whose `directories`/`files` maps are not objects is `SCHEMA_ERROR`;
an unsupported `kind` is `INVALID_INPUT`. With no `inflight` record the result is
`{"reconciled": true, "applied": false, "actions": [], "reason": "No inflight mutations present"}`.
`--apply` writes a timestamped backup (`state.part.json.bak.<ts>` or `state.sqlite3.bak.<ts>`)
before clearing `inflight`, and reports its path as `backup`. Without `--apply` it only reports.

## 3. Persistent download queue (`gft queue` / `gft q`)

The persistent download queue is a first-class CLI command (`gft queue` / `gft q`) and can also
be started as `python -m gofile_tool.jobs.download_queue`.

```bash
gft queue add CODE --queue-dir ./queue --out ./downloads --workers 16
gft queue list --queue-dir ./queue
gft queue status JOB_ID --queue-dir ./queue
# Execute a single queued job with QuickJS auth:
gft queue run JOB_ID --queue-dir ./queue --token-file ./owner.token --auth-mode quickjs
# Drain up to 8 queued jobs in parallel across worker threads:
gft queue drain --queue-dir ./queue --jobs 8 --token-file ./owner.token --auth-mode quickjs
# Request cooperative cancellation or resume an interrupted job:
gft queue cancel JOB_ID --queue-dir ./queue
gft queue run JOB_ID --queue-dir ./queue --token-file ./owner.token --auth-mode quickjs --resume
```

### 3.1. Protocol and exit codes

- Output is the v1 envelope (`--json`, or any non-terminal stdout): the action's payload is
  `data.result`, with `data.action` and `data.queue_schema_version: 1` beside it. On a terminal
  without `--json` the command prints a job table for `list` and key/value lines otherwise. It
  does not accept `--format`, presentation flags, or `--lang`.
- Exit codes follow the shared map (`2` invalid input, `3` auth/not found, `5` partial failure,
  …). A filesystem `OSError` becomes `FILESYSTEM_ERROR` with exit `6`. A bad action is
  `INVALID_INPUT` with exit `2`.
- `drain` returns `{total, completed, failed, jobs}` and raises `PARTIAL_FAILURE` when any job
  did not finish; `run` raises `PARTIAL_FAILURE` unless the job ends in `done`.
- Execution options (`--token-file`, `--resume`, `--proxy`, `--auth-mode`) are rejected for
  `add`, `list`, `status`, and `cancel`. The worker accepts execution options except `--resume`.
  `run` executes exactly one job, so `--jobs` must stay at `1`; `drain --jobs` accepts `1..128`.

To run a drain on a schedule without cron, start the config-driven loop: `gft daemon run --config-file daemon.json` with a job like `{"name": "drain", "command": ["gft", "queue", "drain"], "interval": "5m"}`; every run is journaled and `gft daemon status` reports it (see the [CLI workflows](cli-workflows.md#one-process-many-schedules-gft-daemon) daemon section).

### 3.2. Foreground worker

```bash
gft queue worker --queue-dir ./queue --token-file ./owner.token --auth-mode quickjs --poll-interval 5
```

The optional worker runs in the foreground and uses a queue-scoped lock to prevent two workers
from owning the same queue. It processes queued jobs **one at a time**; `--jobs` values other than
1 and `--resume` are not supported in worker mode. Failed, cancelled, or interrupted jobs are not
automatically retried: inspect them and use `queue run --resume` or `queue drain --resume`
explicitly. SIGINT/SIGTERM stops polling after the current job finishes. A forceful kill can leave
a job in `running` state and requires manual inspection and explicit recovery. The worker does not
install a service, start itself, or persist credentials. Run it under your service manager if needed.
Its final summary is printed as the usual JSON envelope on graceful shutdown.

### 3.3. Operational guarantees and limits (`0.2.8`)

- **Capacity**: Up to **`1,000,000` jobs per queue**, **`512 MiB`** max journal size,
  **`1..1024` file workers per job**, and **`1..128` parallel jobs** in `gft queue drain --jobs`.
- **Job state**: `version: 1`, `kind: "download-queue"`, a 32-character lowercase hex `id`,
  `code`, absolute `out`, `workers`, `verify`, `selection`, `status`, `attempts`, and
  `account_binding`. Statuses are `queued`, `running`, `done`, `failed`, `interrupted`,
  `cancelled`.
- **Account binding**: `run`/`drain` require an explicit account token (`AUTH_REQUIRED`
  otherwise). Each job binds to the SHA-256 fingerprint of the first token that executes it, and
  a different account is refused with `AUTH_REQUIRED` (“Download job belongs to a different
  account”). Raw tokens, passwords, and direct links are never written to disk.
- **Resume and cancel**: a job that is not `queued` needs `--resume`, which first removes any
  stale `cancel` marker. `cancel` on an unfinished job creates and fsyncs that marker and
  returns `cancel_requested`; the running workers observe it cooperatively and the job ends as
  `cancelled`. `cancel` on a finished job is a no-op that returns `done`.
- **Locking**: journals are protected by `SafeStore` process locks; an overlapping run of the
  same destination fails with `BUSY` instead of writing twice.
- **Staged enqueue**: `add` writes a complete journal into a private `.enqueue-<id>` directory
  (`0700`) and renames it into place under the queue index lock, so a crash never leaves a
  partially visible job. A duplicate id is a `COLLISION`.

## 4. Interrupted enqueue and local journal recovery

If enqueue is interrupted before the rename, `.enqueue-<id>` staging folders are ignored by
`list` and by the capacity counter, while broken final job folders surface loud errors rather
than silently disappearing. Inspect `gft queue list --queue-dir ./queue` before re-adding after
an I/O error.

On transfer failure or `SIGINT`, jobs record `interrupted` or `failed` best-effort and require
explicit `--resume` (`gft queue drain --resume` or `gft queue run JOB_ID --resume`) with the
bound account token. `--resume` never bypasses a live OS lock.

Never delete `state.part.json` / `state.sqlite3` by hand to force a fresh upload: that would
duplicate every file already pushed. If duplicates appear remotely, audit with
`gft dedup FOLDER_ID --recursive --json` and prune with
`gft dedup FOLDER_ID --recursive --apply --yes --json`.

## 5. Runtime locks and `gft clean-locks`

```bash
gft clean-locks --json
gft clean-locks ./downloads --json
```

On POSIX systems with `O_NOFOLLOW` and `dir_fd` support, destination locks are zero-litter
advisory files in `{tempdir}/gft-locks-{uid}` (`0700`), named
`{st_dev:x}-{st_ino:x}-{sha256(leaf)[:24]}.lock` (`0600`), so download directories stay clean.
`gft clean-locks [DIRECTORY]` removes unheld runtime lock files and any legacy `.gft-lock-*`
files under the optional target, and returns `{removed, busy, paths}`; a lock that is still held
is counted as `busy` and left alone.

`gft cleanup` completes the same local-state hygiene: it previews (and with `--apply` removes)
orphaned `gft-download-check-*` temp directories (`--older-than`, default `24h`) and stale
`pack-upload` resume journals under `$XDG_STATE_HOME/gofile-tool` (`--resume-older-than`, default
`30d`), reporting them under `resume_journals`. The telemetry `journal.jsonl`, lock files and
symlinks are never candidates, and nothing is deleted without `--apply`.

## 6. Disposable verification downloads (`gft check` / `gft ck`)

```bash
# Offline preview of the plan (no network):
gft check links.txt -n --json
# Real verification downloads under a shared byte budget:
gft check links.txt -x --budget 20GiB -j 8 -w 16 --token-file ./owner.token --auth-mode quickjs
# Use a saved profile (see cli-workflows):
gft check -p weekly -x
```

`gft check` reads up to `1,000,000` codes/URLs from a UTF-8 list (or a profile), downloads the
authorized content, verifies it, and then removes only this run's temporary payloads. Nothing is
downloaded without `-x/--execute`, and execution also requires an explicit byte budget or
`--unlimited`; `-n/--dry-run` overrides an earlier execute flag. `-b/--budget` (alias
`--max-bytes`) is the shared admitted payload ceiling and `-U/--unlimited` explicitly accepts no
ceiling. `-j/--jobs` is `1..256` simultaneous links, `-w/--workers` is `1..1024` parallel files
per link, and `jobs * workers` must stay `<= 4096`. `--continue-on-error` and `--fail-fast`
choose the behaviour after a target fails, `--forward` keeps input order, `--offset N` skips the
first N unique targets, and `--take N` processes at most N unique targets after the offset. The
command emits the v1 JSON envelope with `command: "check"`; the standalone
`gft-check-downloads` entry point is the same program. There is no retention guarantee for the
temporary payloads beyond the run.

## 7. Read-only journal dashboard (`gft webui`)

```bash
# Loopback console with an ephemeral port and a per-process access token:
gft webui --root ~/.local/state/gofile-tool
# Fixed local port, exit after the first successful request (smoke checks):
gft webui --root ./state --port 8787 --once
# The same lookup as JSON, without opening a browser:
gft history ./big.iso --root ./state --json
```

`gft webui` serves `/` (a public shell with no data), `/api/health`, `/api/jobs` and
`/api/history`; every `/api/*` call requires the `X-GFT-Token` header printed at startup, so an
open browser tab cannot read journals on its own. The console never writes, repairs or deletes —
it is a viewer for what `gft job-status`, `gft job-reconcile` and `gft history` already report.
Binding a non-loopback address needs `--allow-remote` plus a strong `GFT_WEB_TOKEN`, and wildcard
binds stay refused; put it behind a TLS reverse proxy, not directly on the internet.

## 8. Release and deployment verification

Validate your target OS, filesystem permissions, optional extras (`quickjs`, `crypto`, `browser`,
`mcp`, `http2`, `zstd`, `keyring`), and container seccomp profile before unattended production
runs. See [releasing](../development/releasing.md) and [verification](../development/verification.md).
