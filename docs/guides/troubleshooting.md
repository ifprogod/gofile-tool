# Troubleshooting, diagnostics and safe recovery (`0.2.8`)

When something fails, always start from `error.code`, the exit code, the version (`gft --version`) and an offline diagnostic. Never post token files, folder passwords, encryption keys or passphrases, raw URLs, or unfiltered logs into issues/chat. The full error-code table lives in the [Automation contract](../reference/automation-contract.md).

## 1. Offline diagnostics and QuickJS first

```bash
gft --version
gft version --json
gft env --json
gft support-bundle -o ./gft-support
gft doctor --local --json
gft doctor --local --out ./diagnostics --diagnostic-file diagnostic-new.json --json
gft doctor --auth-mode quickjs --json
gft doctor --network-only --network-strict --timeout 10 --json
```

- `gft version --json` reports the package version, the distribution version (with `distribution_metadata_stale: true` when the installed metadata disagrees with the running package), the interpreter, platform, install path, entry points, and which optional extras are importable. `gft env --json` reports the resolved configuration — credential *source* rather than value, policy/profiles/plugin-allowlist/cache paths with existence, XDG roots, the proxy reduced to `scheme://host:port`, language, and which `GOFILE_*`/`GFT_*`/proxy variables are set. `gft support-bundle -o DIR` writes `version.json`, `environment.json`, and a `manifest.json` with each file's byte length and SHA-256; it never contains credential bytes, file contents, or remote metadata, so the directory can be attached to an issue as-is. `gft env --diff ./gft-support` (or any directory that holds a bundle's `environment.json`) then compares the running configuration with that bundle and reports the dotted keys that are `changed`, `added`, or `removed`, plus `identical` and the `differences` count — offline, with credentials still reduced to their source. Both commands run offline and create no client.
- `doctor --local --fix-plan` adds `data.fix_plan`: one entry per check that is not `ok`, with the concrete commands that would resolve it (`PLATFORM_SUPPORT` → the container/WSL2 options, `OUTPUT_DIRECTORY` → a writable `-o`, `PROXY_CONFIGURATION` → `gft env --json` with the reported proxy shape, `BROWSER_SANDBOX` → drop `--browser-no-sandbox`, `TOKEN_PROVIDER` → install the `quickjs` extra, `RCLONE` → install rclone for `serve --mount`, or serve WebDAV to any client). It never runs a command, and `--fix-plan` without `--local` is `INVALID_INPUT`.
- `doctor --local` creates no network client, reads no token, creates no guest, opens no browser, calls no endpoint and emits no telemetry. It rejects every command other than `doctor`, any target, `--network-only`, `--export-token`, `--token-file`, `--token-stdin`, `--password-env`.
- The report contains only local facts from an allowlist: version, Python, platform, `filesystem_guard`, the four extras `playwright` / `quickjs` / `cryptography` / `mcp`, `proxy_configured`, and the checks `PLATFORM_SUPPORT`, `OUTPUT_DIRECTORY`, `PROXY_CONFIGURATION`, `BROWSER_SANDBOX`, `TOKEN_PROVIDER`, `RCLONE`. `RCLONE` only looks `rclone` up on `PATH` (it never runs it and reports presence, not the resolved path), so a missing mount dependency shows up here instead of at `serve --mount` time.
- `--diagnostic-file` is create-only; an existing file is a `COLLISION`. Relative names are placed under `--out`.
- `doctor --network-only` probes fixed HTTPS endpoints without creating an account; add `--network-strict` to exit `4` (`NETWORK_ERROR`) when an endpoint is unreachable.

## 2. Quick error-code reference

| Code (`exit`) | Meaning | What to do |
|---|---|---|
| `INVALID_INPUT` (`2`) | Invalid argument, path, configuration or state | Read `error.message`; check syntax with `gft help COMMAND` and the [option catalog](../reference/cli-options.md) |
| `UNSAFE_PATH` (`2`) | Unsafe name or path (symlink, `..`, control names, escaping the root, destination not user-owned or group/world-writable) | Drop `--strict` if you accept the warning; pick another destination; check directory ownership |
| `COLLISION` (`2`) | Destination exists (downloaded file, encrypted file, extracted member, `--export-token`, job, diagnostic bundle) | Rename the destination, remove the old file, or use the matching flag: `--force` (`--export-token`, `sign`, `skill install`), `--overwrite` (`archive-download`), `--resume` (upload jobs, queues) |
| `AUTH_REQUIRED` (`3`) | Missing credential, missing owner rights, wrong account for the job, missing vault passphrase, missing MCP scope | See section 4 |
| `ACCESS_DENIED` (`3`) | Service denied access (HTTP `401`/`403`, `error-owner`, `error-notOwner`, `error-limits`, `error-token`, `error-wrongToken`, `error-accountId`, or `error-notPremium` with `401`/`403`) | Check the token, ownership and content code; this response does **not** confirm whether the content code exists |
| `NOT_FOUND` (`3`) | No content, folder, job, journal, plugin or lock (HTTP `404`, `error-notFound`) | Recheck the content code, `--job-dir`, `--queue-dir` |
| `PREMIUM_REQUIRED` (`3`) | Service reports an account-tier restriction (`error-notPremium` without `401`/`403`) | Use an account with the required rights; this is a service limit |
| `PASSWORD_REQUIRED` (`3`) | Content requires a password | Pass `--password-env VAR_NAME` (variable holding the plain password; the client hashes SHA-256 itself) |
| `CONTENT_EXPIRED` (`3`) | Content has expired | Use `gft lifecycle … --lifecycle-action keepalive --yes` before expiry, or restore from a copy |
| `CONTENT_FROZEN` (`3`) | File is in cold storage (`isFrozen`) | Wait for the service to unfreeze; GFT never bypasses service access requirements |
| `POLICY_DENIED` (`3`) | The local `gft.policy.toml` refused the command (deny list, dry-run-only list, overwrite ban, per-run byte cap) | Edit the policy, plan with `--dry-run`, or set `GFT_POLICY_BYPASS=1` (audit-logged); see [policy & guardrails](policy-and-guardrails.md) |
| `NETWORK_ERROR` (`4`) | Network, TLS, proxy, timeout or HTTP `5xx` failure | See section 5 |
| `RATE_LIMIT` (`4`) | HTTP `429` or `error-rateLimit` | See section 5 |
| `DEADLINE` (`4`) | Supervisor time budget exhausted | See section 5 |
| `BUSY` (`4`) | Destination lock held by another process, or MCP `--max-concurrent` exceeded | Wait for the other process, run `gft clean-locks`, or raise `--max-concurrent` |
| `PARTIAL_FAILURE` (`5`) | Part of the operation failed (some files, some jobs, one management item, ambiguous remote state) | Inspect `data`/journal before retrying; never delete the journal |
| `INTEGRITY_ERROR` (`5`) | Hash, size, signature, GCM tag or audit hash chain mismatch | See section 7 |
| `SCHEMA_ERROR` (`6`) | Response or data has the wrong shape (invalid JSON, corrupt journal, manifest not an object, plugin type mismatch, download URL not an HTTPS Gofile subdomain) | Check the data source; for journals use `gft job-status` |
| `API_ERROR` (`6`) | Service error outside the groups above (e.g. a webhook returning an error code) | Read `http_status`; retry later |
| `FILESYSTEM_ERROR` (`6`, or `1` with `gft queue`) | Filesystem operation failed | Check permissions, disk space, and whether the destination is a directory or file |
| `WORKER_ERROR` (`6`) | Supervisor could not start a worker, or a worker returned invalid JSON | Re-run with `--json`; check the Python/venv of `gft` |
| `INTERNAL_ERROR` (`6`) | Unexpected failure | Report with `error.code`, the version and `gft doctor --local --json` |
| `WEBSITE_TOKEN_UNAVAILABLE` (`6`) | Could not mint `X-Website-Token` | See section 3 |
| `LIMIT_EXCEEDED` (`6`) | Safety ceiling exceeded (extracted files/bytes, tar members, envelope header size) | Narrow the scope or use the right tool; see [runtime limits](../reference/limits.md) |
| `BUDGET_EXCEEDED` (`6`) | `gft check` exceeded `--budget` / `--max-bytes` | Raise the budget, split the list, or use `--offset` / `--take` |
| `INSUFFICIENT_SPACE` (`6`) | `gft check` hit the free-space safety margin (`--min-free-bytes`, default `64 MiB`) | Free disk space or change the temp directory |
| `RESULT_TOO_LARGE` (`6`) | MCP result exceeded `--max-result-bytes` | Narrow the query (`max_files`, `page_size`) or raise the ceiling |
| `APPROVAL_REQUIRED` (`6`) | A scoped MCP tool needs a one-time approval token | Only raised when embedding `ScopePolicy`; see the [MCP guide](mcp.md) |
| `CANCELLED` (`130`) | User cancel (`SIGINT`) or `cancel_event` set | Check remote state before re-running any mutation |

## 3. `WEBSITE_TOKEN_UNAVAILABLE` (missing browser or container sandbox)

- **Fastest fix (recommended)**: install `python -m pip install 'gofile-tool[quickjs]'` and pass `--auth-mode quickjs` (or `--auth-mode auto`). QuickJS runs in-process with a `64 MiB` RAM limit, executes the script in ~80 ms (first call ~210 ms including the `wt.obf.js` fetch; the token is cached in-process for up to 10 minutes) and works on rootless/read-only containers with no Chromium or X11/GTK libraries.
- If you must use `--auth-mode browser`: install `gofile-tool[browser]`, run `python -m playwright install chromium` (and `install-deps chromium` on Linux), and see `docker/README.md` for the seccomp profile. `Browser token provider timed out` means Chromium did not return a token in time.
- `--auth-mode api` skips `websiteToken` minting entirely; account/tier permissions still apply.
- `--browser-no-sandbox` is only for isolated, unprivileged containers; it always appends a warning to `warnings`.

## 4. `AUTH_REQUIRED`, `ACCESS_DENIED`, `PREMIUM_REQUIRED`, `NOT_FOUND`, `PASSWORD_REQUIRED`

- The CLI never accepts raw tokens on `argv`. Use `--token-file FILE` (`chmod 600` on POSIX), `--token-pool FILE` (`0600`), `--token-keyring service:account`, `GOFILE_TOKEN`, or `--token-stdin`.
- `--token-stdin` needs a piped/redirected `stdin` containing exactly one printable ASCII line of at most `8192` bytes. It does **not** work with `stream-upload`, `stream-download`, `serve`, `tui`, `git-lfs`, `batch -`, with `guest`, and must not be combined with `--token-file`, `--token-pool`, `--token-keyring` or `GOFILE_TOKEN`.
- `gft login --export-token FILE` with no token source (`--token-file`, `--token-pool`, `--token-keyring`, `--token-stdin`, `GOFILE_TOKEN`) prompts for a hidden token on the terminal; if `stdin` is not a terminal it returns `AUTH_REQUIRED`.
- HTTP `401`/`403` with `error-notPremium` is classified as `ACCESS_DENIED` because Gofile may return this code both for content that does not exist and for insufficient rights. Only `error-notPremium` without `401`/`403` is `PREMIUM_REQUIRED`.
- Guest `upload`, `archive-upload`, `stream-upload` require `--export-token FILE`; without it the command returns `INVALID_INPUT` before creating an account.
- Encryption vault (`gft repo`): `backup`, `snapshots`, `restore` and `check` return `AUTH_REQUIRED` when `--key-env` is missing, snapshot metadata is encrypted too. An unencrypted vault rejects passphrases with `INVALID_INPUT`.
- Download queue: `run`/`drain` need an explicit account token, and jobs are bound to the SHA-256 fingerprint of the token that started them; switching accounts is rejected.
- MCP: network tools need `--allow-network` plus `GOFILE_TOKEN`; with `--scope`, every enabled tool must be covered by the granted scope, otherwise the launcher prints `Invalid MCP policy: …` and exits `2`.

## 5. `RATE_LIMIT` (HTTP `429`), `NETWORK_ERROR`, `DEADLINE`, `BUSY`

- On HTTP `429`: lower `--workers` / `--segments`, honor `Retry-After`, or configure `--token-pool ./pool.tokens` with valid accounts so the client rotates safely. `--adaptive-rate` enables AIMD pacing.
- For slow uploads over long distances: use `--upload-region fastest` so the client measures latency in parallel and picks the nearest cluster.
- `NETWORK_ERROR` is automatically retried within the `--retries` budget only for GET requests, uploads rejected with `429`/`5xx`, or when no bytes were sent yet. Failures after bytes were sent (read timeout, reset, truncated body) are **never** re-sent automatically.
- On `DEADLINE`: the supervisor kills the worker process tree (SIGKILL per process group on POSIX, `taskkill /T /F` on Windows) and exits `4` with “process-tree termination may be incomplete”. Termination may not have finished, so **check remote state** or run `gft job-reconcile` before re-running mutations, and inspect `--export-token` files.
- `BUSY` from a destination lock means another process is writing the same destination. Run `gft clean-locks [DIRECTORY] --json` to clear locks nobody holds; live locks are counted in `busy` and kept.
- `SIGINT` returns `CANCELLED` (exit `130`). With `gft queue`, a running job is marked `interrupted` and needs `--resume`.
- A taken port is refused before any Gofile call: `gft serve`, `gft webui`, and `gft mcp` all answer
  `INVALID_INPUT` with `Address already in use` (exit `2`), and `--port 0` picks an ephemeral port instead.
  Until `0.2.8` this reached the operator as `FILESYSTEM_ERROR: Filesystem operation failed: Address already in
  use`, whose "check free space" advice was wrong for a port conflict.

## 6. Recovering inflight upload jobs, queues and locks

```bash
# Inspect the journal (auto-detects state.part.json and state.sqlite3):
gft job-status --job-dir ./upload.job --json
gft job-status --job-dir ./upload.job --summary --json   # counts only, no per-line decode

# Find out which job already uploaded a file, and the remote id it got (read-only, no API call):
gft history ./dataset/part-0001.parquet --root . --json
gft history --root ./jobs --size 4718592 --sha256 HEX --limit 5 --json

# Safely reconcile files stuck inflight after a network drop/crash:
gft job-reconcile --job-dir ./upload.job --apply --auth-mode quickjs --token-file ./owner.token --json

# Continue the upload after reconciliation:
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --resume --auth-mode quickjs --token-file ./owner.token --json

# Download queue: inspect, cancel cooperatively, continue:
gft queue list --queue-dir ./queue
gft queue status JOB_ID --queue-dir ./queue
gft queue cancel JOB_ID --queue-dir ./queue
gft queue run JOB_ID --queue-dir ./queue --token-file ./owner.token --auth-mode quickjs --resume

# Clear idle lock files no process holds:
gft clean-locks ./downloads --json

# Sweep gft-download-check-* temp dirs a SIGKILL/power loss left behind:
gft cleanup --json                 # preview only (default)
gft cleanup --apply --json         # delete directories idle for over 24h
```

- `--resume` is rejected with `INVALID_INPUT` when the source, content, account or destination changed since job creation; with `PARTIAL_FAILURE` when unreconciled `inflight` records remain; with `COLLISION` when the job exists and `--resume` was not passed.
- `job-reconcile` classifies each record: `confirmed_done`, `absent_reset_pending`, `confirmed_folder`, `absent_folder`. Multiple matching results are `PARTIAL_FAILURE` (“Ambiguous remote state”), never auto-pick one.
- **Never** hand-delete `state.part.json` / `state.sqlite3` to force a fresh upload, that duplicates every file already pushed to the destination. If duplicates already exist on Gofile, inspect with `gft dedup FOLDER_ID --recursive --json` then clean with `gft dedup FOLDER_ID --recursive --apply --yes --json`.
- Leftover `.enqueue-<id>` directories after an incident are safely skipped; a complete-but-corrupt job directory reports a clear error instead of vanishing.
- `gft cleanup` sweeps `gft-download-check-*` directories left by a SIGKILL or power loss: preview by default, remove only what has been idle longer than `--older-than` (default `24h`), and never follow symlinks.

## 7. Decode failures (`INTEGRITY_ERROR`), archive extraction (`INVALID_INPUT`, `LIMIT_EXCEEDED`) and `COLLISION`

- For `decrypt` / `archive-download --key-env` / `envelope-decrypt`: a wrong password, wrong private key, tampered data or a truncated stream raises `INTEGRITY_ERROR` at the first `1 MiB` frame with a bad GCM tag, without emitting corrupt output. A wrong key or `context` in `decrypt_filename` is also `INTEGRITY_ERROR`.
- `encrypt`, `decrypt` and both envelope commands write atomically and reject existing destinations with `COLLISION`; do not delete an old destination unless you are sure it is expendable.
- For `archive-download` / `archive-extract`: `SafeTarExtractor` rejects with `INVALID_INPUT` (exit `2`) any member with `..`, absolute paths, symlinks, hardlinks, FIFO/device nodes, duplicate names or unknown types; a non-tar file is `INTEGRITY_ERROR`, and an existing destination is `COLLISION` (only `archive-download --overwrite` overwrites). Default limits: `100,000` members, `16 GiB` per file, `64 GiB` total extracted, exceeding a ceiling is `LIMIT_EXCEEDED`.
- `INTEGRITY_ERROR` on upload means remote metadata does not match the source and the remote file **may already exist**; on download it means size or hash mismatch. Always check remote state before retrying.
- `audit-verify` returns `INTEGRITY_ERROR` when the audit JSONL hash chain breaks (with `broken_at` position and verified record count). `verify-sig` returns `INTEGRITY_ERROR` when a manifest lacks `gft_signature`, the envelope has unknown fields, the public key does not match the trusted signer, or the Ed25519 signature is wrong.

## 8. MCP (`gft-mcp`) and Agent Skill (`gft skill`) incidents

- Use the real `gft-mcp` binary in a virtualenv with Python `>=3.11` and the `[mcp]` extra. If missing, the launcher prints `MCP requires Python >=3.11 and pip install 'gofile-tool[mcp]'.` and exits `2`.
- Every startup policy error prints `Invalid MCP policy: …` (stderr) and exits `2` **before** the server runs: out-of-range flags, `--host/--port/--path` with `stdio`, unresolvable host, occupied port, missing `GOFILE_TOKEN`, missing scope, `--download-root` without `--allow-network`.
- Tool results contain only `code` and a fixed remediation message; `BUSY` means `--max-concurrent` is reached; `RESULT_TOO_LARGE` means the JSON exceeded `--max-result-bytes`. See the [MCP guide](mcp.md).
- To verify the bundled Agent Skill package, run `gft skill check --json`; after upgrading, run `gft skill install -o ~/.claude/skills --force --json`.

## 9. When Gofile changes its API (website script and token breakage)

Gofile is an unofficial API: the website script (`wt.obf.js`), its salt and the token window change without notice. The tool fetches the script at runtime and `gft doctor` fingerprints it, so a change is visible before it turns into mysterious failures:

```bash
# Fingerprint the website script; doctor compares it with the previous run:
gft doctor --json
# -> "website_script_sha256": "…"
# When the script changed, doctor warns once with both hashes (old -> new).
```

Recovery playbook:

1. Upgrade gofile-tool and re-run `gft doctor`; the change warning disappears once the new script is handled.
2. If tokens then fail with `AUTH_REQUIRED` / `ACCESS_DENIED`, switch `--auth-mode` (section 3): `quickjs` is the fastest to fix, `browser` needs Playwright, `api` skips website tokens entirely (account permissions still apply).
3. Website tokens rotate on a 4-hour bucket — read [website token rotation](gofile-token-rotation.md) before assuming the tool broke.
4. If it still fails, open an issue with the `gft doctor --json` output (script SHA and provider state only — never your token).

## 10. Things not to do

- Never pass tokens, passwords or private keys via `argv`, shell history variables, or URLs.
- Do not use `--retry-guest` unless you accept creating additional guest accounts.
- Do not re-run mutations after `DEADLINE` or `CANCELLED` without checking remote state.
- Do not disable hash verification (`--no-verify`) or the sandbox (`--browser-no-sandbox`) just to “make it run”.
- Do not paste raw worker `stderr` into reports: the supervisor keeps only the warning “Worker stderr omitted to prevent sensitive data exposure”.
