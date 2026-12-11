# Offline operations, SQLite/JSON upload journals, and persistent download queue (`0.2.3`)

## Offline doctor and diagnostic bundle

```bash
# Offline preflight check: zero network calls, zero token reads, zero browser launches.
gft doctor --local --json
# Export a create-only, 0600 private JSON diagnostic bundle on POSIX.
gft doctor --local --out downloads --diagnostic-file diagnostic.json --json
# Live check using the ~80ms embedded QuickJS website-token sandbox:
gft doctor --auth-mode quickjs --json
```

`doctor --local` never creates a network client, reads token files, mints guest accounts,
launches browsers, contacts remote endpoints, or emits telemetry. Explicit credential,
network, target, and token-export flags are rejected in `--local` mode, and environment
credentials are ignored. Diagnostics are built from a strict allowlist of local facts
rather than redacting arbitrary logs: proxy strings, tokens, environment variables,
hostnames, raw user paths, and exception bodies are never exported.

## Ten-million-file upload journals (`json` & `sqlite`) and `job-reconcile`

```bash
# High-scale recursive upload using O(1) SQLite WAL journaling and 32 parallel workers:
gft upload ./dataset --recursive --folder-id FOLDER_ID \
  --job-dir ./upload.job --journal-backend sqlite --upload-workers 32 \
  --auth-mode quickjs --token-file ./owner.token --json

# Inspect journal progress offline (auto-detects state.part.json or state.sqlite3):
gft job-status --job-dir ./upload.job --json

# Reconcile uncertain inflight records after a crash/power loss before resuming:
gft job-reconcile --job-dir ./upload.job --apply --auth-mode quickjs --token-file ./owner.token --json
gft upload ./dataset --recursive --folder-id FOLDER_ID \
  --job-dir ./upload.job --journal-backend sqlite --resume --reconcile \
  --auth-mode quickjs --token-file ./owner.token --json
```

### Journal backends and ceilings (`0.2.3`)

| Property | `json` backend (`state.part.json`) | `sqlite` backend (`state.sqlite3`) |
|---|---|---|
| Maximum files per job | `10,000,000` | `10,000,000` |
| Checkpoint complexity | Full atomic rewrite (`<= 512 MiB`) | **O(1) incremental SQLite WAL transaction** |
| Parallel `--upload-workers` | `1..256` (thread-safe lock) | **`1..256` (recommended for `>10,000` files)** |
| Local pre-hashing | Multi-core SHA-256 + MD5 pool | Multi-core SHA-256 + MD5 pool |
| Crash `inflight` guard | Halts replay until reconciled | Halts replay until reconciled |

When a worker is interrupted mid-POST (`inflight`), `gofile-tool` refuses blind replay
to prevent duplicate remote files. `gft job-reconcile` (or `--resume --reconcile`)
queries the destination folder across up to `1,000,000` pages, matches `(name, size, md5)`,
promotes verified remote matches to `done`, resets confirmed-absent entries to `pending`,
flags ambiguous multiple matches as `conflict`, and writes a timestamped backup before
persisting `--apply`.

## Persistent download queue (`gft queue` / `gft q`)

In `0.2.3 beta thử nghiệm 1`, the persistent download queue is available both as a first-class CLI command
(`gft queue` / `gft q`) and via `python -m gofile_tool.jobs.download_queue`.

```bash
gft queue add CODE --queue-dir ./queue --out ./downloads --workers 16
gft queue list --queue-dir ./queue
gft queue status JOB_ID --queue-dir ./queue
# Execute a single queued job with QuickJS auth and multi-segment Range downloads:
gft queue run JOB_ID --queue-dir ./queue --token-file ./owner.token --auth-mode quickjs
# Drain up to 8 queued jobs in parallel across worker threads:
gft queue drain --queue-dir ./queue --jobs 8 --token-file ./owner.token --auth-mode quickjs
# Request cooperative cancellation or resume an interrupted job:
gft queue cancel JOB_ID --queue-dir ./queue
gft queue run JOB_ID --queue-dir ./queue --token-file ./owner.token --auth-mode quickjs --resume
```

### Operational guarantees and limits (`0.2.3`)

- **Capacity**: Up to **`1,000,000` jobs per queue**, **`512 MiB`** max journal size,
  **`1..1024` file workers per job**, and **`1..128` parallel jobs** in `gft queue drain --jobs`.
- **Auth modes**: Accepts `--auth-mode {browser,quickjs,auto,api}` and `--proxy URL` on
  `run` and `drain`.
- **Account binding**: Each job binds to the SHA-256 fingerprint of the first runtime
  account token used to execute it. Changing accounts on `--resume` is refused; raw tokens,
  passwords, and direct links are never written to disk.
- **Locking and zero-litter cleanup**: Per-job locks prevent overlapping runs (`BUSY`).
  On POSIX, lockfiles live in `/tmp/gft-locks-{uid}` (`0700`) so target directories stay
  completely clean; `gft clean-locks` sweeps any idle lockfiles safely.
- **Staged enqueue & cooperative cancel**: `add` stages `.enqueue-<id>` privately before
  atomic publication under the index lock. `cancel` writes and fsyncs a cancellation
  marker observed cooperatively by active transfer workers.

## Interrupted enqueue and local journal recovery

If enqueue is interrupted before rename, `.enqueue-<id>` staging folders are ignored by
`list` and capacity counters while broken final job folders surface loud errors rather
than silently disappearing. Inspect `gft queue list --queue-dir ./queue` before re-adding
after an I/O error.

On transfer failure or `SIGINT`, jobs record `interrupted` or `failed` best-effort and
require explicit `--resume` (`gft queue drain --resume` or `gft queue run JOB_ID --resume`)
with the bound account token. `--resume` never bypasses a live OS lock.

## Release and deployment verification

Validate your target OS, filesystem permissions, optional extras (`quickjs`, `crypto`,
`browser`, `mcp`), and container seccomp profile before unattended production runs. See
[releasing](../development/releasing.md) and [verification](../development/verification.md).
