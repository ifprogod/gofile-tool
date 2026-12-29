# Frequently asked questions about `gofile-tool` (`0.2.7`)

Short answers first, links after.

## What is `gofile-tool`?

An **unofficial**, verified file-transfer CLI, Python SDK, and MCP server for gofile.io: upload, download, sync, encrypted archives, FastCDC-deduplicated backups, a local HTTP/WebDAV/S3 gateway, Git LFS, and an Agent Skill, all with stable JSON output and documented exit codes so scripts and AI agents can drive it. Not affiliated with gofile.io.

## What are the command names?

`gofile-tool` (distribution name) → CLI `gft` (preferred), aliases `gofile-tool` and `gf` → Python `import gofile_tool` → MCP server `gft-mcp` → Agent Skill `gft skill`. One implementation, four names; `gft --help` lists everything.

## How do I install it?

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version
```

Python 3.11+ for the project, including `[mcp]`. Extras: `[quickjs]` browser-free token minting (recommended), `[crypto]` encryption/signing, `[browser]` Playwright, `[http2]`, `[zstd]`, `[keyring]`, `[all]`. Full matrix: [installation](installation.md).

## How do I authenticate without a browser?

Use `--auth-mode quickjs` (default `auto` prefers it): the website token is minted by an embedded QuickJS sandbox in about 80 ms, no Chromium, no X11. Measured total first call: ~209 ms including the script fetch. Alternative: `--auth-mode api` skips website tokens entirely. Details: [website token rotation](gofile-token-rotation.md).

## Where do tokens and config live?

Tokens: `--token-file FILE` (mode `0600`), `--token-pool FILE`, `--token-keyring service:account`, `GOFILE_TOKEN`, or `--token-stdin`, never raw tokens on `argv`. Config honours `XDG_CONFIG_HOME` (profiles) and `XDG_CACHE_HOME` (temp-download locks); defaults are `~/.config/gofile-tool/` and `~/.cache/`.

## Why do I get `ACCESS_DENIED` with `error-notPremium`?

Because Gofile returns that code both for tier limits **and** for content it will not confirm exists. Only `error-notPremium` *without* `401`/`403` is `PREMIUM_REQUIRED`. See the [error-code table](troubleshooting.md).

## An upload died halfway. Do I re-run it?

Yes, safely, with the same `--job-dir`:

```bash
gft job-reconcile --job-dir ./upload.job --apply --auth-mode quickjs --token-file ./owner.token --json
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --resume --json
```

Never delete the journal by hand (it duplicates files remotely). Full recovery flow: [troubleshooting §6](troubleshooting.md).

## What happens when I upload the same file name — does it overwrite?

No — Gofile creates a new record for every same-name upload. For a verified replacement use `--replace` with a single file and `--folder-id`: upload under a temporary name → compare the local MD5 → only on a match delete the old records → rename back to the original. See [cli-upload §7](cli-upload.md).

## Can I run several tokens to pool premium quota?

`--token-pool` **rotates** tokens when a 429 arrives (each retry uses another token from the pool) — that is a legitimate fallback. **Merging the quotas** of several accounts into one shared limit is something the tool deliberately does not do: it abuses Gofile's quota accounting, violates the terms of service, and shifts the risk onto you rather than the tool. A pool means rotating when throttled, not multiplying quota.

## Should I disable hashing (`--no-verify`) to upload faster?

No need: MD5 runs locally and costs far less than talking to the network — it does not measurably slow uploads. `--no-verify` **removes verification**, it does not speed anything up: corrupt bytes would pass. Keep the default (hash + size check); use `--no-verify` only when you verify elsewhere.

## What do the exit codes mean?

`2` invalid input / unsafe path / collision · `3` auth, access, not found, tier, password, expiry · `4` network, rate limit, deadline, busy · `5` partial failure or integrity · `6` schema, API, filesystem, internal, token-unavailable · `130` cancelled. Full table: [automation contract](../reference/automation-contract.md).

## Is there an MCP server for Claude / Cursor?

Yes: `gft-mcp` with up to 12 scoped tools, four resources and three prompts, `stdio`, `streamable-http`, or legacy `sse`, read-root sandboxed, no delete tool by default. Setup for Claude Code, Cursor, and other MCP hosts: [MCP guide](mcp.md).

## Windows supported?

No. Supported targets are Linux and macOS (POSIX; `Operating System :: POSIX` / `MacOS` classifiers). Termux/Android works on builds without hard links since `0.2.3`. Windows-only need? The ecosystem list has GUI/downloader options: [ecosystem](../ecosystem/gofile-projects.md).

## Does it work on Termux / Android?

Yes. Core CLI uploads, downloads, verification, and JSON output work on Termux (including Python builds without `os.link` since `0.2.4`). Install the lightweight extras without a browser:

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto]'
gft doctor --local --json
```

Use `--auth-mode quickjs` (no Chromium required) or `--auth-mode api`. Avoid `[browser]` on Termux. See the [installation guide](installation.md) for Python version and extras details.

## How do I verify a download or upload actually matched?

`gft verify FILE --sha256 EXPECTED --json` locally; transfers compare size + MD5 with the remote and report `verified_remote` / `md5_ok`. Integrity mismatches exit `5` (`INTEGRITY_ERROR`).

## Why does my MCP call return `UNSAFE_PATH`?

MCP path arguments are **relative to the operator's read root**; absolute paths, `..`, and symlinks are rejected by design. Pass `"source": "."` or a relative subpath. Details: [MCP guide §4.1](mcp.md).

## Is `gft git-lfs` input validated?

Yes. Malformed JSON exits `2` (`INVALID_INPUT`); a valid JSON value that is not an object is rejected the same way; events before `init` return protocol error lines with exit `0` (Git LFS custom-transfer semantics).

## How large can a `pack-upload` get?

There is no fixed byte ceiling on a pack itself: without parity, `pack-upload` splits a file into as many chunks as needed at `--chunk-size` (minimum `MIN_CHUNK_BYTES` = 1 MiB, default `DEFAULT_CHUNK_BYTES` = 64 MiB; see `src/gofile_tool/transfers/pack/limits.py`).

With Reed-Solomon parity (`--parity-shards`), `src/gofile_tool/transfers/erasure.py` caps the pack at `MAX_DATA_SHARDS = 128` data shards, `MAX_PARITY_SHARDS = 64` parity shards, and `MAX_TOTAL_SHARDS = 255` total shards. Instead of refusing larger files, `pack-upload` raises `chunk_size` to the smallest whole MiB that keeps the pack at or below 128 data shards and emits a warning. Each parity shard is padded to that raised `chunk_size`, so `pack_extra_bytes(total_size, chunk_size, parity_shards)` adds `parity_shards * raised_chunk_size` bytes on top of the source file. Policy preflights in `gft.policy.toml` check `total_bytes + pack_extra_bytes(...)` against your byte budget before uploading.

**Worked example (100 GiB, default 64 MiB chunk, `--parity-shards 4`):**
- At 64 MiB, 100 GiB would need `1,600` data shards (over `128`).
- `chunk_size` is raised to `ceil(100 GiB / 128)` rounded up to 1 MiB = **800 MiB** (`838,860,800` bytes), giving **128** data shards.
- Parity adds `4 × 800 MiB` = **3,200 MiB** (**3.125 GiB**, `3,355,443,200` bytes) via `pack_extra_bytes`.
- `gft.policy.toml` budgets **103.125 GiB** (`110,729,625,600` bytes) total.

## Does `pack-upload` resume after an interruption?

Yes. Every completed part is recorded in a per-source journal under the state directory, and the next run of the same file re-verifies each recorded part (spec size, fresh source SHA-256, live remote check) before skipping it — an interrupted pack costs only the missing parts. The journaled pack folder is reused so re-uploaded parts and the fresh manifest stay together. Use `--no-resume` to ignore the journal and re-upload everything; packs built without a full-source digest (single-pass) never journal.

## Is there a background daemon?

`gft daemon run --config-file FILE` runs one loop of operator-supplied commands (`.json`/`.toml`: `name`, exact `command` argv, `interval`, optional `timeout`) and journals every run to `$XDG_STATE_HOME/gofile-tool/daemon/journal.jsonl`; `gft daemon status` summarizes it. It stops cleanly on SIGTERM and never auto-starts, writes service files, or manages processes — pair it with cron/systemd or `gft schedule-recipe` when you want the OS to own the schedule.

## Where should I report bugs or ask questions?

GitHub issues: https://github.com/ifprogod/gofile-tool/issues, include `gft --version`, `gft doctor --local --json`, and the failing `error.code`. Never paste tokens, passwords, or direct URLs.

## Related reading

- [Upload from the command line](cli-upload.md) · [Python SDK](python-sdk.md) · [MCP server](mcp.md)
- [Troubleshooting](troubleshooting.md) · [CLI workflows](cli-workflows.md) · [Ecosystem](../ecosystem/gofile-projects.md)
