# Automation contract v1 (`0.2.8`)

Always request `--json` in scripts and agents, and inspect **both** the process exit code and `ok`. `--stream-json` additionally prints JSON Lines progress events, each with `"schema_version": "1"`, before the envelope: `upload` emits `upload_start`, one `file_done` per file, and `upload_done` (a `download` rejects the flag with `INVALID_INPUT`, so read `data.files` from the envelope instead), and every long-running command (`sync`, `pack-upload`, `pack-download`, `archive-upload`, `archive-download`, `stream-upload`, `stream-download`, `dedup`, `repo`, `backup-run`, `backup-drill`, `lifecycle`, `batch`, `pack-heal`, `verify`) emits `command_start` before its first network call, one `item_done` per finished item the result reports (`pushed`, `pulled`, `uploaded`, `downloaded`, `groups`, `parts`, `files`, `items`, `results`), and `command_done` with `ok` and `elapsed_ms` — a failed run still emits its `command_done` with `ok: false` before the error envelope, which stays the last stdout line — parse events until the final line, then parse that line as the usual envelope. Two commands intentionally bypass the envelope on `stdout`: `stream-download` to `stdout` streams raw binary file payload bytes, and `git-lfs --lfs-mode transfer` speaks the Git LFS JSON-Lines protocol (a failure envelope goes to `stderr`).

```json
{"schema_version":"1","ok":false,"command":"download","data":{"files":[],"total":1,"failed":1},"error":{"code":"PARTIAL_FAILURE","message":"1 of 1 files failed","retryable":false,"http_status":null,"api_status":null},"warnings":[]}
```

## 1. Envelope Schema & Stability

The authoritative JSON Schema is bundled at `gofile_tool/schema.json` (`gft schema --json`):

```python
import json
from importlib.resources import files

schema = json.loads(files("gofile_tool").joinpath("schema.json").read_text(encoding="utf-8"))
```

| Field | Type | Contract |
|---|---|---|
| `schema_version` | `"1"` (const) | Unchanged across `0.2.x` (`0.2.8`). |
| `ok` | boolean | `true` implies `error` is `null`; `false` implies `error` is an object. |
| `command` | string or `null` | Canonical command name as listed by `gft commands` (`download`, `upload`, `check`, …). `null` when the argument parser rejected the invocation before a command was known. |
| `data` | any | Command payload; `null` on early failures. |
| `error` | object or `null` | `code`, `message`, `retryable` are required; `http_status` is an integer or `null`; `api_status` is an allowlisted string or `null`; `suggestion` is a fixed next step or `null`. No other keys. |
| `error.suggestion` | string or `null` | A fixed next step: the flag, command, or file to use. Most codes carry one code-wide hint from a closed table; a few failures carry a command-specific hint instead (for example `gft check --execute` without a budget names `-b/--max-bytes` and `-U/--unlimited`). It never embeds exception detail, caller paths, credentials, or URLs taken from the failure. |
| `warnings` | `list[str]` | May be non-empty (e.g., withheld worker stderr notice, `--dry-run` token-export skip, size-only verification notice, experimental `restore`/`empty-recycle` endpoint warnings, skipped unsafe remote names). |

- `info` preserves Gofile's `{status, data, metadata}` payload under `data.data`; `download` places per-file records under `data.files`; `batch` places per-target summaries under `data.jobs`.
- `error.message` and `warnings` localize according to `--lang {en,vi}` / `GFT_LANG`, whereas `error.code`, `http_status`, `api_status`, exit codes, and `data` keys **never** change across languages. Always branch on `error.code`.
- Presentation flags (`--theme`, `--width 40..1000`, `--rows 1..100000`, `--compact`, `--no-color`) affect Rich TTY rendering only and never truncate or alter JSON.
- A usage error detected by the argument parser (unknown option, missing value, missing command) is still reported as a v1 envelope: `ok: false`, `command: null`, `data: null`, `error.code: "INVALID_INPUT"`, exit `2`. The one exception is a bare `gft` on an interactive terminal, which prints the command overview and exits `0`; the same call with stdout piped or redirected is a usage error, so automation always sees the failure.
- The hard CLI deadline (`--deadline`, default `7200 s` for transfer commands and `300 s` otherwise) is enforced by the supervisor. On expiry the envelope carries `DEADLINE` (exit `4`) and may add the warning that worker stderr was withheld; inspect remote state before re-running a mutation.

### 1.1. Separate Protocol Contracts

| Surface | Document | Notes |
|---|---|---|
| `gft` CLI | v1 envelope (`schema_version: "1"`) | This page. |
| `gft queue` / `gft q` | v1 envelope; the queue payload sits under `data.result` with `data.action` and `data.queue_schema_version: 1` | Own parser that accepts `--json`; no `--format`, presentation flags, or `--lang`. Without `--json` on a terminal it prints a table. |
| `gft check` / `gft ck` (`gft-check-downloads`) | v1 envelope with `command: "check"` | Own parser; `gft check --help` lists its flags. The standalone `gft-check-downloads` entry point runs the same program. |
| `gft-mcp` | MCP JSON-RPC `CallToolResult` | `structured_content` is `{"ok": true, "data": …}` or `{"ok": false, "error": {"code", "message"}}`. `tools/list` publishes the separate `GofileToolMCPResultV1` output schema; read-only annotations are advisory, not permissions, and `data` remains tool-specific. See the [MCP guide](../guides/mcp.md). |
| Control-plane audit log | JSON Lines, hash-chained, optionally Ed25519-signed per record | `gft audit-verify AUDIT_JSONL` fails with `INTEGRITY_ERROR` when the chain is broken; with `--verify-pubkey HEX` it also fails when a `sig` does not authenticate its record (`--strict` additionally rejects unsigned records). |

### 1.2. `--stream-json` progress events

Every event is one JSON object on its own stdout line, carries `"schema_version": "1"` plus
`event`, and is additive: the final envelope keeps its documented shape and stays the last line.

| Event | Emitted by | Fields |
|---|---|---|
| `command_start` | every long-running command, before its first network call | `event`, `command` |
| `item_done` | the same commands, one per finished item the result reports | `event`, `command`, `kind` (the result key the row came from: `pushed`, `pulled`, `uploaded`, `downloaded`, `groups`, `parts`, `files`, `items`, `results`), plus `path`, `file`, `name`, `ok`, `skipped`, `size`, `bytes`, `state` when that row carries them |
| `command_done` | the same commands, also when they fail | `event`, `command`, `ok`, `elapsed_ms` |
| `upload_start` | `upload` — a single file, a recursive tree, or an idempotency replay — before the first byte | `event`, `total_files`, `total_bytes` |
| `file_done` | `upload`: one per finished file, including files skipped by a journal or idempotency replay | `event`, `file`, `ok`, `skipped`, `file_id`, `size`, `sha256` |
| `upload_done` | `upload`: after the last file | `event`, `uploaded`, `skipped`, `failed` |

```text
{"schema_version": "1", "event": "command_start", "command": "sync"}
{"schema_version": "1", "event": "item_done", "command": "sync", "kind": "pushed", "path": "docs/guide.md", "ok": true, "size": 4212}
{"schema_version": "1", "event": "command_done", "command": "sync", "ok": true, "elapsed_ms": 1834}
{"schema_version": "1", "ok": true, "command": "sync", "data": {...}, "error": null, "warnings": []}
```

- Only identity and progress fields are copied from the result row, so an event never invents a
  value the envelope does not also contain. A row that carries none of those keys still produces
  `item_done` with `event`, `command`, and `kind`.
- Events are written line by line and flushed; the envelope is still printed once, at the end, so
  a consumer can pipe stdout into `jq -c` and keep the last line as the summary.
- The flag is an option, not a global switch: every command that streams advertises it in
  `gft help COMMAND`, and any other command rejects it as `INVALID_INPUT` (`Option(s) not used by 'gft
  version': --stream-json`) instead of silently ignoring it. `download` is the notable non-streaming
  transfer: its per-file progress reaches only the Rich progress bar, so automation reads
  `data.files` from the envelope instead of waiting for `file_done`.
- Two commands never put the envelope on stdout while streaming: `stream-download` writes raw
  payload bytes there, and `git-lfs --lfs-mode transfer` speaks the Git LFS JSON-Lines protocol,
  where a failure envelope goes to `stderr`.

## 2. Deterministic Exit Codes

| Exit | Error Codes | Meaning |
|---:|---|---|
| `0` | *(none)* | Operation succeeded (`ok: true`) |
| `2` | `INVALID_INPUT`, `UNSAFE_PATH`, `COLLISION` | Bad arguments, symlink/traversal/permission violation, or existing target collision |
| `3` | `AUTH_REQUIRED`, `ACCESS_DENIED`, `NOT_FOUND`, `PREMIUM_REQUIRED`, `PASSWORD_REQUIRED`, `CONTENT_EXPIRED`, `CONTENT_FROZEN` | Missing/rejected credentials, missing content, tier gate, required folder password, expired or frozen content |
| `4` | `NETWORK_ERROR`, `RATE_LIMIT`, `DEADLINE`, `BUSY` | Connectivity failure, HTTP 429 exhaustion, deadline reached, or active lock / admission limit |
| `5` | `PARTIAL_FAILURE`, `INTEGRITY_ERROR` | Per-file or per-job failure, SHA-256/MD5/GCM/Merkle mismatch, or broken audit chain |
| `6` | `SCHEMA_ERROR`, `API_ERROR`, `FILESYSTEM_ERROR`, `WORKER_ERROR`, `INTERNAL_ERROR`, `WEBSITE_TOKEN_UNAVAILABLE`, `LIMIT_EXCEEDED`, `BUDGET_EXCEEDED`, `INSUFFICIENT_SPACE`, `RESULT_TOO_LARGE`, `APPROVAL_REQUIRED`, and any unrecognized code | Malformed upstream payload, local I/O failure, worker crash, missing signing runtime, or a hard ceiling |
| `130` | `CANCELLED` | Interrupted via `SIGINT` / `SIGTERM` |

`GofileError.exit_code` implements exactly this table; a code that is not listed maps to `6`. The `gft queue` parser follows the same table: it reports an `OSError` as `FILESYSTEM_ERROR` with exit `6`.

`retryable: true` is diagnostic metadata for idempotent reads, it is **never** a license to blindly replay uploads, folder creations, or deletions without checking remote state or running `gft job-reconcile`.

## 3. Complete Error-Code Catalog

Every `GofileError` code raised by the runtime, its exit code, and the usual `retryable` flag. The flag is set per raise site; the table lists the value used by the transport and the job subsystems.

| Code | Exit | `retryable` | Raised when |
|---|---:|---|---|
| `INVALID_INPUT` | 2 | false | An argument, flag, path, unit, or policy value is rejected before any remote call (including parser errors, MCP startup policy, and Gofile `error-field` / `error-contentsId` / `error-tags` responses), or an unsafe tar member is rejected during local extraction. |
| `UNSAFE_PATH` | 2 | false | A symlink, traversal component, device node, wrong owner/permission, or — with `--strict` — an unsafe remote name is encountered. |
| `COLLISION` | 2 | false | The destination file, token export, skill directory, scheduled job, or control-plane principal already exists. |
| `AUTH_REQUIRED` | 3 | false | No token is available, an owner token is required, an encrypted repository is missing `--key-env`, an MCP scope is not granted, or a control-plane token is invalid. |
| `ACCESS_DENIED` | 3 | false | Gofile refused: `error-owner`, `error-notOwner`, `error-limits`, `error-rootFolder`, `error-protectedFolder`, `error-token`, `error-wrongToken`, `error-accountId`, HTTP `401`/`403`, or `error-notPremium` with `401`/`403`. |
| `POLICY_DENIED` | 3 | false | The local `gft.policy.toml` refused the command (deny list, dry-run-only list, overwrite ban, or the per-run byte cap); set `GFT_POLICY_BYPASS=1` for an audited override. See [Policy & guardrails](../guides/policy-and-guardrails.md). |
| `NOT_FOUND` | 3 | false | Content, folder, keyring secret, or backup does not exist (HTTP `404` or `error-notFound`), or a local path given to a command does not exist (`FileNotFoundError`). |
| `PASSWORD_REQUIRED` | 3 | false | The folder needs a password; supply it through `--password-env`. |
| `PREMIUM_REQUIRED` | 3 | false | Unambiguous account-tier gate (`error-notPremium` without `401`/`403`). |
| `CONTENT_EXPIRED` | 3 | false | The content metadata reports an expired item. |
| `CONTENT_FROZEN` | 3 | false | The storage server reports the file as frozen. |
| `NETWORK_ERROR` | 4 | true | Connection, DNS, proxy, TLS, or read timeout failure, or HTTP `5xx`. |
| `RATE_LIMIT` | 4 | true | HTTP `429` or `error-rateLimit` (also S3 and webhook throttling). |
| `DEADLINE` | 4 | true | The per-request budget, retry wait, or hard CLI deadline was reached. |
| `BUSY` | 4 | false | Another process holds the lock, or an MCP call exceeds `--max-concurrent`. |
| `PARTIAL_FAILURE` | 5 | false | Some files or queued jobs failed; inspect `data`. |
| `INTEGRITY_ERROR` | 5 | false | Size, MD5, SHA-256, GCM tag, Merkle digest, or audit hash-chain mismatch, or a truncated stream. |
| `SCHEMA_ERROR` | 6 | false | Malformed upstream payload, missing field, unreadable manifest, or a listing ceiling (`1,000,000` pages, depth `1024`) was reached. |
| `API_ERROR` | 6 | false | An unclassified Gofile or webhook response. |
| `FILESYSTEM_ERROR` | 6 | false | Local I/O failure: guarded store, keyring, journal, hash cache, skill install, web console start, or a path the process may not read (`PermissionError`). |
| `WORKER_ERROR` | 6 | false | The supervisor could not start the worker, or the worker exited without a valid result. |
| `INTERNAL_ERROR` | 6 | false | Unexpected internal failure, or a bundled Agent Skill mismatch. |
| `WEBSITE_TOKEN_UNAVAILABLE` | 6 | false | No `X-Website-Token` provider is available (QuickJS or Chromium missing, sandbox failure, or timeout). |
| `LIMIT_EXCEEDED` | 6 | false | A hardening budget, archive member/byte ceiling, or `GFTENC03` header/frame ceiling was exceeded. |
| `BUDGET_EXCEEDED` | 6 | false | The disposable-download payload budget was exceeded. |
| `INSUFFICIENT_SPACE` | 6 | false | The temporary-storage safety margin was not met. |
| `RESULT_TOO_LARGE` | 6 | false | An MCP tool result exceeds `--max-result-bytes`. |
| `APPROVAL_REQUIRED` | 6 | false | An MCP tool in an approval-gated scope was called without a single-use approval token. |
| `CANCELLED` | 130 | false | `SIGINT` / `SIGTERM`, or a `cancel_event` set by the caller. |

`INTEGRITY_ERROR` is the one exception to the `retryable` column: the download worker raises it with `retryable: true` when it reset an invalid local partial (HTTP `416`), when size or checksum verification failed, or when a full-body fallback was incomplete (`transfers/download_worker/`), because that transfer can be replayed from the start.

`gft doctor --local` reports advisory check identifiers in `data.checks[].code`, `PLATFORM_SUPPORT`, `OUTPUT_DIRECTORY`, `PROXY_CONFIGURATION`, `BROWSER_SANDBOX`, `TOKEN_PROVIDER`, and `RCLONE`, with `status` `ok` or `warning`. `PLATFORM_SUPPORT` is `ok` on Linux and macOS and warns on any other platform, where the POSIX write path (issue #94) is not available yet. These are diagnostic labels, not `GofileError` codes, and never change the exit code.

### 3.1. How Gofile Responses Map to Codes

`decode_response` accepts a response only when the HTTP status is `2xx` **and** the JSON `status` is `ok`. Every other response is classified without echoing the body:

| Condition | Code | `retryable` |
|---|---|---:|
| `error-owner`, `error-notOwner`, `error-limits`, `error-rootFolder`, `error-protectedFolder` | `ACCESS_DENIED` | false |
| `error-field`, `error-contentsId`, `error-tags` | `INVALID_INPUT` | false |
| HTTP `429` or `error-rateLimit` | `RATE_LIMIT` | true |
| HTTP `>= 500` | `NETWORK_ERROR` | true |
| `error-notPremium` with HTTP `401`/`403` | `ACCESS_DENIED` | false |
| `error-notPremium` otherwise | `PREMIUM_REQUIRED` | false |
| HTTP `401`/`403`, `error-token`, `error-wrongToken`, `error-accountId` | `ACCESS_DENIED` | false |
| HTTP `404` or `error-notFound` | `NOT_FOUND` | false |
| Non-JSON body | `SCHEMA_ERROR` | false |
| Anything else (including `2xx` with an unrecognized status) | `API_ERROR` | false |

## 4. Provider Status Allowlist

To prevent reflecting untrusted or secret-bearing proxy/server strings in error envelopes, `decode_response` preserves `api_status` **only** for this verified allowlist:

`ok`, `error-rateLimit`, `error-notPremium`, `error-token`, `error-wrongToken`, `error-accountId`, `error-notFound`, `error-notOwner`, `error-owner`, `error-limits`, `error-field`, `error-contentsId`, `error-tags`, `error-rootFolder`, `error-protectedFolder`.

Any unrecognized status string sets `api_status` to `null`. HTTP `401`/`403` with `error-notPremium` maps to `ACCESS_DENIED` because Gofile may return it for nonexistent or unauthorized IDs; `PREMIUM_REQUIRED` is reserved for unambiguous tier gates.

## 5. Environment Variables

The runtime reads only these variables. Names passed to `--key-env`, `--password-env`, `--identity-key-env`, `--sign-key-env`, `--gateway-auth-env`, and `--webhook-secret-env` are chosen by the operator; the examples in the documentation use `GFT_KEY` and `GFT_SIGN_KEY` by convention only.

| Variable | Read by | Effect |
|---|---|---|
| `GOFILE_TOKEN` | CLI, SDK (`resolve_token`), queue, `gft-mcp` | Account token used when no `--token-file`, `--token-pool`, `--token-keyring`, `--token-stdin`, or explicit SDK `token` is supplied. |
| `GOFILE_PROXY` | SDK transport | Exclusive forward-proxy URL when `--proxy` / `proxy=` is absent; must name a scheme (`http`, `https`, `socks5`, `socks5h`), host, and port. |
| `GOFILE_PROXY_PREFIX` | SDK/CLI transport | Explicit HTTPS reverse-proxy prefix. The trusted proxy receives full Gofile URLs and authorization headers. |
| `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` | Requests transport | Optional readable CA-bundle file; TLS verification remains enabled. The browser token provider does not support a custom bundle. |
| `GFT_LANG` | CLI, SDK (`i18n`) | Message language (`en` or `vi`) when `--lang` is absent. Codes, exit codes, and data keys are never localized. |
| `NO_COLOR` | CLI output | Disables ANSI color in Rich output; JSON is unaffected. |
| `GOFILE_PASSWORD` | `gft-mcp` | Plaintext folder password used by every remote MCP tool; hashed per Gofile's protocol before use. |
| `GFT_WEB_TOKEN` | `gft webui` | Access token of the local web console (`>= 32` characters and `>= 12` distinct characters). A random per-process token is generated when it is unset. |
| `GFT_TEST_GIT_LFS` | Test suite only | Path to a `git-lfs` binary for the optional real-agent integration tests. |
| `XDG_CONFIG_HOME` | CLI (`gft profile`) | Absolute base directory for the profile config file; unset or relative falls back to `~/.config`. |
| `XDG_CACHE_HOME` | CLI (`gft check` temp-download, `download --use-cache` blobs) | Absolute base directory for the `--lock-dir` default and the blob cache root; unset or relative falls back to `~/.cache`. |
| `GFT_CACHE_MAX_BYTES` | CLI (`download --use-cache`, `cache`) | Positive integer byte count overriding the default 5 GiB blob-cache LRU quota. |

Token resolution order in the SDK is explicit `token`, then `token_pool.current()`, then `GOFILE_TOKEN`, then the OS keyring entry named by `keyring_account`. The CLI does not chain those sources: it accepts only one of `--token-file`, `--token-pool`, and `--token-keyring` (more than one is `INVALID_INPUT`), rejects `--token-stdin` together with `--token-file`, `--token-pool`, `--token-keyring`, or `GOFILE_TOKEN`, and falls back to `GOFILE_TOKEN` only when no explicit source is given.

## 6. Python SDK, Durable Journals, Queue & MCP Boundaries

```python
from gofile_tool import Gofile, GofileError, TokenPool

pool = TokenPool(["tok_primary", "tok_secondary"])
with Gofile(token_pool=pool, auth_mode="auto", timeout=20, deadline=300) as client:
    try:
        quota = client.quota()
        results = client.download("CODE", "downloads", workers=16, segments=8)
        assert all(item["ok"] for item in results)
    except GofileError as error:
        print(error.code, error.retryable, error.as_dict()["message"])
```

- **SDK exceptions**: `GofileError(code, message, *, retryable=False, http_status=None, api_status=None)` exposes `code`, `retryable`, `http_status`, `api_status`, `exit_code`, and `as_dict()`. `str(error)` is always English; `as_dict()["message"]` honors `i18n.set_language(...)`.
- **Durable state scrubbing**: `error_summary(exc, limit=200)` stores only the exception type, the `GofileError` code, and text with every URL reduced to scheme and host, so capability links and presigned query strings never reach a journal, queue record, or scheduler entry.
- **Upload journals (`json` & `sqlite`)**: `upload --recursive` supports up to `10,000,000` files via `state.part.json` (`<=512 MiB`) or `state.sqlite3` (O(1) SQLite WAL). Interrupted `inflight` mutations are reconciled via `gft job-reconcile --job-dir DIR --apply`.
- **Queue payload**: `gft queue` emits envelope v1 on every action; the action's payload is `data.result` (`list` returns a job array, `add`/`status`/`cancel`/`run`/`drain`/`worker` return their state object) with `data.action` and `data.queue_schema_version: 1` alongside it.
- **MCP results**: `gft-mcp` tool results carry `structured_content` `{"ok": true, "data": …}` or `{"ok": false, "error": {"code", "message"}}` with `is_error` set; messages are fixed remediation texts, never exception details.
- **Frontend & presentation**: `commands`, `examples`, `profile`, `skill`, `queue`, and `plugin` emit the v1 CLI envelope (`--theme`, `--width 40..1000`, `--rows 1..100000`, and `--compact` affect Rich TTY rendering only, never JSON output).

## 7. `gofile-tool` vs raw `curl`

A one-line `curl` call works for a quick manual upload, whereas `gft` adds a stable contract for scripts and CI:

```bash
# Raw curl
curl -sS -F "file=@./photo.jpg" -F "folderId=FOLDER_ID" https://upload.gofile.io/uploadfile

# gofile-tool
gft upload ./photo.jpg --folder-id FOLDER_ID --json
```

What `gft` adds on top of raw `curl`:

- **Browser-free token minting**: `--auth-mode quickjs` (or `api`) handles website token setup without manually scraping tokens or running Chromium.
- **Retries with documented exit codes**: transient errors are classified into retryable/non-retryable failures and mapped to fixed exit codes (`2`, `3`, `4`, `5`, `6`, `130`).
- **Journal and resume**: recursive uploads write an atomic journal (`state.part.json` or `state.sqlite3`) so interrupted runs reconcile and resume safely.
- **Stable JSON envelope**: every command emits a consistent `schema_version: "1"` response (`ok`, `command`, `data` or `error`) plus MD5/SHA-256 verification.
