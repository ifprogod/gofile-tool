# Upload files to Gofile from the command line (`0.2.8`)

`gft upload` is the non-interactive way to push files and folders to [gofile.io](https://gofile.io) from a shell, a cron job, or a CI pipeline: stable JSON on stdout, documented exit codes, resumable journals, and no browser required.

- Full flag catalogue: [CLI reference](../reference/cli.md) · [Generated option catalog](../reference/cli-options.md).
- This guide covers version **`0.2.8`**. No example passes a raw token on the command line.

## 1. Install and authenticate in one minute

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto]'
gft --version
gft doctor --local --json
```

Authentication for uploads needs an owner or guest token. Export one once, then reuse the file (mode `0600`):

```bash
gft guest --export-token ./acc1.token --json
```

`--auth-mode quickjs` (extra `[quickjs]`) mints the website token inside the process in about 80 ms without a browser; `--auth-mode api` skips website tokens entirely. See the [troubleshooting guide](troubleshooting.md) for `AUTH_REQUIRED` details.

## 2. First upload: one file, JSON out

```bash
gft upload ./photo.jpg --folder-id FOLDER_ID --json
```

The JSON envelope is the same shape every command uses (`schema_version`, `ok`, `command`, `data` or `error`, see the [automation contract](../reference/automation-contract.md)). The `data` payload carries `file_id`, `size`, `md5`, `sha256` and `verified_remote`, so a script can record exactly what landed without parsing prose.

Use `gft help upload` to list every flag offline; `gft examples upload` prints a runnable example.

## 3. Folders, parallelism, and the closest upload region

```bash
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --upload-workers 8 --upload-region fastest --json
```

- `--recursive` walks the local tree and **requires `--job-dir`** (the crash-safe journal — see section 4); `--upload-workers 1..256` parallelises file uploads.
- `--upload-region fastest` probes regional endpoints and picks the lowest-latency one (`eu-par`, `na-phx`, `na-nyc`, `ap-sgp`, `ap-hkg`, `ap-tyo`, `ap-syd`, `sa-sao` also exist as fixed choices).
- `--adaptive-rate` enables AIMD pacing when the link is shared.
- `--max-rps N` keeps the tool below N API requests per second (the cooperative mode: yield to the service instead of tripping its 429 threshold); `0` disables it.
- Add `--public` only when the content must be public; default is private to your account.

## 4. Resumable uploads: journal, crash, resume

Large or unreliable transfers should carry a journal directory. The journal is atomic (JSON snapshot or SQLite WAL) and survives `SIGKILL`:

```bash
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --json
```

After a crash or `Ctrl-C`:

```bash
gft job-status --job-dir ./upload.job --summary --json
gft job-reconcile --job-dir ./upload.job --apply --auth-mode quickjs --token-file ./acc1.token --json
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --resume --auth-mode quickjs --token-file ./acc1.token --json
```

Rules that matter:

- Never delete `state.part.json` / `state.sqlite3` by hand, that re-uploads everything and duplicates files on the remote. If duplicates appear anyway, audit with `gft dedup FOLDER_ID --recursive --json`.
- `--resume` refuses with `INVALID_INPUT` when the source, account, or destination changed since the job was created, and with `PARTIAL_FAILURE` while `inflight` records are still unreconciled.
- `job-reconcile` reports `confirmed_done` / `absent_reset_pending` / `confirmed_folder` / `absent_folder`; ambiguous rows are never auto-picked.

## 5. Verify what actually landed

```bash
gft verify ./photo.jpg --sha256 EXPECTED_SHA256 --json
gft info CONTENT_ID --json
```

`upload()` hashes SHA-256 + MD5 before sending and compares size/MD5 with the remote response; `verified_remote` in the result is the machine-readable proof. A mismatch after upload raises `INTEGRITY_ERROR` (exit `5`), check the remote state before retrying.

For a batch-level spot check, `upload --verify-sample 5` re-downloads a deterministic 5% sample (`--verify-sample-seed` pins the selection) and compares SHA-256 against what the upload recorded; a mismatch that survives one retry fails the command with `INTEGRITY_ERROR` (exit `5`) and leaves a `verify_sample` report in `data`.

## 6. Non-interactive patterns (CI, cron, agents)

| Concern | Pattern |
|---|---|
| Token on disk | `--token-file ./owner.token` with `chmod 600`; never on `argv`, never in URLs |
| Machine-readable output | always pass `--json`; check `ok` plus `error.code` |
| Exit codes | `2` invalid input · `3` auth/permission/not found · `4` network/rate limit · `5` integrity/partial · `130` cancelled |
| Rate limits (HTTP 429) | lower `--workers`, or `--token-pool ./pool.tokens` to rotate accounts, plus `--adaptive-rate` |
| Idempotence | `--dry-run` plans without writing; `--job-dir` + `--resume` makes retries safe |
| Stale-tree guard | `upload --dry-run --sign-plan` → later `upload --plan-token TOKEN` re-plans and refuses a changed tree before any network call |
| Duplicate sends | `--idempotency-key KEY` (or bare `--idempotency-key` for an auto key) replays the stored result on retry instead of uploading twice |
| Progress for agents | `--stream-json` prints `upload_start`/`file_done`/`upload_done` JSON Lines before the final envelope (still the last stdout line) |
| Offline checks | Planning and validation are offline: `upload --dry-run` computes the plan without network, `gft verify` compares against a local hash |

## 7. Safely replacing a same-name file (`--replace`)

Uploading the same name on Gofile does **not** overwrite — every run creates another record and folders fill up with duplicates. `--replace` cleans up in the safe order (single file + `--folder-id` + owner token only):

1. Upload the new file under a **temporary name** `name.gftrep-xxxx`.
2. Compare the local MD5 with the response — on mismatch the **temp copy is deleted** and the command fails, **the old copy stays untouched**.
3. Only after the bytes verify: delete the old records (every same-name record in one `DELETE`), then rename the new file back to the original name.

If networking fails during delete/rename, the error states the temporary name and id so you can recover manually. `--recursive` (directory upload) keeps append semantics — `--replace` is not evaluated there.

```bash
gft upload ./report.pdf --folder-id FOLDER_ID --replace --json
```

## 8. When to use a different upload command

| Need | Command |
|---|---|
| One huge file, zero temp disk, optional Reed–Solomon parity | `gft pack-upload FILE --parity-shards 4` |
| Stream straight from a pipe or stdin-like handle | `gft stream-upload` |
| Directory as an encrypted `.tar.gz` / `.tar.zst` | `gft archive-upload DIR --key-env GFT_KEY` |
| Keep a local folder continuously in sync | `gft sync SOURCE --folder-id FOLDER_ID` |
| Git LFS object transfer | `gft git-lfs` (custom transfer agent) |

`pack-upload` keeps a per-source resume journal under the state directory: an interrupted run is re-verified on the next run and only missing or changed parts are uploaded again (`--no-resume` forces a fresh full upload). Parts are wire-compressed automatically (`--compression auto`: deflate/zstd when beneficial, `off` sends raw bytes), and `gft pack-inspect --json` reports the real per-part codec and wire size so the savings are visible. When the journal reuses parts, the plain and Rich output print a `resumed: N/M parts skipped` line (JSON reports `resumed_parts`), and on POSIX the journal stays owner-only: file `0600`, state directory `0700`, re-tightened on every append (best-effort). Runs that share a source digest are serialized: an advisory lock file
(`gft.pack-resume.<sha256>.lock`, `0600`) is held for the resume decision and for every
journal append, so a second concurrent run waits up to five seconds and then fails with
`BUSY` (exit code `4`, `retryable: true`) instead of interleaving appends with a trim
rewrite; a lock file left behind by a killed process never blocks anything, because the
operating system drops the lock with the process. One journal is
retained per source digest for the lifetime of the state directory, so `gft cleanup` prunes the stale ones by age
(`--resume-older-than`, default `30d`, denial is the default until you pass `--apply`):

```bash
# Preview which resume journals and temp directories cleanup would remove:
gft cleanup --json
# Remove only what has been idle for the thresholds you pass:
gft cleanup --apply --resume-older-than 30d --older-than 24h
```

## 9. Related reading

- [Python SDK: `upload()` and friends](python-sdk.md)
- [MCP server for Claude / Cursor](mcp.md)
- [Frequently asked questions](faq.md)
- [Gofile website token rotation and why downloaders break](gofile-token-rotation.md)
- [Troubleshooting and error codes](troubleshooting.md) · [CLI workflows](cli-workflows.md)
