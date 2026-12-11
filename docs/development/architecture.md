# Architecture (`0.2.3`)

## 1. Layered Module Map (`112` Runtime Modules)

| Subsystem | Modules | Responsibility |
|---|---|---|
| **Public Facade** | `src/gofile_tool/__init__.py`, `client.py`, `core.py`, `errors.py`, `i18n.py` | Lazy top-level exports (`Gofile`, `GofileError`, `TokenPool`, `__version__`), context-managed SDK v2 client, structured exit-code mapping, and EN/VI presentation catalog |
| **API & Quota** | `api/transport.py`, `api/contents.py`, `api/management.py`, `api/quota.py`, `api/dedup.py` | Keep-alive `HTTPAdapter(64, 1024)` pool (`_SessionLease`), GET retry/429 `TokenPool` rotation, `1,000,000`-page traversal, owner mutations, 30-day sliding `ipTraffic` quota, remote `(size, md5)` deduplication (`dedup_folder`), and zero-bandwidth server-side `clone_content` |
| **Authentication** | `authentication/provider.py`, `authentication/quickjs_provider.py`, `authentication/browser.py`, `authentication/token_pool.py`, `authentication/token_file.py` | `QuickJSTokenProvider` (~80 ms embedded `64 MiB` sandbox, `8 MiB` script ceiling), ephemeral Playwright Chromium (`BrowserTokenProvider`), `auto`/`api` modes, thread-safe `TokenPool`, and `0600` token/pool file validation |
| **Cryptography** | `crypto.py` | Streaming `GFTENC01` authenticated encryption/decryption (AES-256-GCM + PBKDF2-HMAC-SHA256 `200,000` iterations (GFTENC01 compatibility) + `1 MiB` frame counter + EOF tag; GFTENC02 adds Argon2id/X25519) |
| **Filesystem Guards** | `filesystem/paths.py`, `filesystem/source.py`, `filesystem/store.py`, `filesystem/locks.py`, `filesystem/posix_guard.py`, `filesystem/portable_guard.py` | Gofile URL/code normalization, POSIX `openat`/`O_NOFOLLOW` descriptor anchoring, atomic hardlink no-clobber publication, and zero-litter `/tmp/gft-locks-{uid}` runtime locks |
| **Transfer Engines** | `transfers/download.py`, `transfers/download_worker.py`, `transfers/upload.py`, `transfers/upload_stream.py`, `transfers/upload_tree.py`, `transfers/upload_plan.py`, `transfers/upload_regions.py`, `transfers/sync.py`, `transfers/pack.py`, `transfers/archive.py`, `transfers/stream_io.py`, `transfers/limiter.py`, `transfers/refresh.py`, `transfers/planning.py` | `1..1024`-worker downloads + `1..128`-segment HTTP `Range` (`os.pwrite`), `1 MiB` upload streaming, `fastest` region prober, `1..256`-worker recursive uploads + multi-core pre-hashing, zero-disk `_SliceStream` `pack-upload`, `SafeTarExtractor` `archive-download`, zero-disk `stdin`/`stdout` pipe streaming, 4-mode `sync`, and shared `BandwidthLimiter` + `progress_callback` |
| **Durable Jobs & Queues** | `jobs/journal.py`, `jobs/reconcile.py`, `jobs/download_queue.py`, `jobs/temp_downloads.py` | Dual-backend `10,000,000`-file upload journals (`state.part.json` `<=512 MiB` and `SQLiteJournal` `state.sqlite3` O(1) WAL), `reconcile_upload_job`, `1,000,000`-job `DownloadQueue` (`drain --jobs 1..128`), and `check` (`ck`) |
| **CLI & Bundled Skill** | `cli/parser.py`, `cli/supervisor.py`, `cli/subprocess_worker.py`, `cli/engine.py`, `cli/extended_commands.py`, `cli/profiles.py`, `cli/skill_cli.py`, `cli/catalog.py`, `cli/command_help.py`, `cli/completion.py`, `cli/presentation.py`, `skill/` | Hard-deadline process-tree supervisor (with direct binary `stdin`/`stdout` pass-through under `termination_guard()` for `stream-upload`, `stream-download`, and `batch -`), `16 MiB` profiles, Rich `1000x100000` tables, and bundled official Agent Skill (`gft skill`) |
| **MCP Integration** | `integrations/mcp/launcher.py`, `server.py`, `policy.py`, `execution.py` | Stdio MCP server (SDK `2.3.x`) exposing up to 8 operator-gated tools (`plan_upload`, `job_status`, `info`, `tree`, `quota`, `dedup`, `download`, `upload`) |

## 2. Key Architectural Flows in `0.2.3`

### 2.1. Multi-Segment `Range` Download & Zero-Litter Atomic Commit
1. `download.py` normalizes the target, traverses up to `1,000,000` pages (`max_depth` `1024`), and validates all destination paths against Unicode/case/sidecar collisions before spawning `1..1024` workers.
2. Under `/tmp/gft-locks-{uid}`, `download_worker.py` opens an anchored `.part` file + identity manifest. For files `>= 2 MiB` when `--segments > 1`, it probes `Range: bytes=0-0` (`206 Partial Content`), pre-sizes the `.part` file, and downloads `1..128` byte ranges concurrently using `os.pwrite` without seek races.
3. Full-file MD5 is verified against server metadata before atomic hardlink publication refuses any existing destination (`COLLISION`).

### 2.2. Binary Pipe Pass-Through vs Supervised JSON Worker
- Standard commands run in `cli/subprocess_worker.py` with arguments/tokens passed over child `stdin` JSON and structured v1 envelopes captured from child `stdout` under the hard process-tree deadline watchdog.
- Commands that stream raw binary bytes or target lists over `stdin`/`stdout` (`stream-upload`, `stream-download`, `batch -`) execute directly via `engine.main(argv)` inside `termination_guard()` so child worker JSON IPC never corrupts binary pipes (`--token-stdin` is explicitly rejected on those commands).

### 2.3. Dual Journal Protocol (`json` & `sqlite`) + `job-reconcile`
- `open_journal(job_dir, backend=...)` provides a uniform interface backed either by atomic `state.part.json` (`<=512 MiB`) or `SQLiteJournal` (`state.sqlite3`, `PRAGMA journal_mode=WAL`, O(1) incremental row updates for up to `10,000,000` files).
- Before any upload POST, `inflight` is persisted durably. If the process crashes mid-POST, `reconcile_upload_job` inspects remote folder pages, matches `(name, size, md5)`, writes a timestamped backup, and resolves entries to `done`, `pending`, or `conflict` without blind duplicate uploads.
