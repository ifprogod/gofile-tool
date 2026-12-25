# Downloads from the command line (`0.2.6`)

`gft download` (alias `dl`) pulls accessible files into a local destination
**without silently overwriting**: an existing path with different content fails
with `COLLISION`, partial files are reserved, and publication is atomic.

## Basic usage

```bash
gft download CONTENT_ID -o ./downloads --auth-mode quickjs --json
gft dl CONTENT_ID -o ./downloads -w 16 --segments 8 --token-file ./acc1.token --json
```

## Parallelism: workers and segments

| Flag | Meaning |
| --- | --- |
| `-w` / `--workers` | Parallel files per run (`1..1024`, default `4`) |
| `--segments` | Parallel HTTP `Range` segments per file (`1..128`, default `1`; only files `>= 2 MiB`, at least `1 MiB` per segment) |
| `--resume-segments` | Persist the `.part.gftseg` segment bitmap so an interrupted multi-segment download resumes where it stopped |
| `--adaptive-schedule` | Shrink segment concurrency when throughput collapses; a failed or overdue segment is requeued once at the back of the line |
| `--region-probe` | Probe the file's candidate store hosts over HTTPS at transfer start and download from the lowest-latency one (host rewrite only — no mid-transfer failover) |
| `--adaptive-rate` | AIMD congestion-aware worker/request pacing |

```bash
# Resumable multi-segment download with an adaptive schedule:
gft download CONTENT_ID -o ./downloads --segments 16 --resume-segments \
  --adaptive-schedule --region-probe --auth-mode quickjs --json
```

## Content-addressed cache (`--use-cache`)

| Flag / setting | Meaning |
| --- | --- |
| `--use-cache` | Reuse verified blobs from the local content-addressed cache; verified downloads fill it |
| `--cache-size SIZE` | Blob cache quota with LRU eviction (default `5G`, env `GFT_CACHE_MAX_BYTES`) |
| Cache root | `$XDG_CACHE_HOME/gofile-tool/blobs` (default `~/.cache/gofile-tool/blobs`) |

```bash
# Serve repeat downloads from the cache under a 10 GiB quota:
gft download CONTENT_ID -o ./downloads --use-cache --cache-size 10GiB \
  --auth-mode quickjs --json
```

## Integrity and rate control

- `--verify` enables hashes; `--no-verify` explicitly degrades to size-only
  validation (a deliberate risk trade-off).
- `--limit-rate` / `--rate` caps aggregate bytes/sec (`0` = unlimited);
  `--adaptive-rate` paces requests instead of a hard cap.

## Filters and planning

`--include` / `--exclude` (one POSIX glob each), `--min-size` / `--max-size`,
`--max-files`, and `-n` / `--dry-run` (metadata only, no content transfer).
`--refresh-links` retries a denied link once with identity checks.

## See also

- [CLI workflows](cli-workflows.md) — pipes, streaming, archives and the quick reference.
- [Operations & queue](operations-and-queue.md) — durable queues (`gft queue`) for many targets.
- [Automation contract](../reference/automation_contract.md) — exit codes, retries and deadlines.
