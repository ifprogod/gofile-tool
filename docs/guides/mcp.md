# MCP server (`gft-mcp` `0.2.7`): install, 12 scoped tools, 4 resources + 3 prompts, and safe operation

## 1. Status and architecture

`gft-mcp` implements the standard MCP protocol on the **MCP Python SDK `2.4.x`** (`mcp>=2.4,<2.5`), requiring **Python 3.11+**. The server starts from the dedicated **`gft-mcp` entrypoint** (there is no `gft mcp` subcommand) and supports three transports: `stdio` (default), `streamable-http`, and the legacy `sse` transport for older MCP clients.

Up to **12 tools**, **4 resources**, and **3 prompts** are registered, determined entirely by the operator's startup policy:

- Two local tools are always on: `gofile_plan_upload`, `gofile_job_status` (no network, no credentials).
- The ten remote tools and all four resources (`gofile_content_preview`, `gft://quota`, `gft://config`, `gft://last-run`) are registered only with the matching `--allow-*` flag **and** `GOFILE_TOKEN`.
- The three prompts (`pre-upload-checklist`, `diagnose-failure`, `safe-delete`) are static procedure text with no data access, so they are always registered.
- The server reads both JSON journals (`state.part.json`) and **SQLite WAL** (`state.sqlite3`), plans up to `10,000,000` entries at depth `1024`, and downloads with `1..1024` workers × `1..128` HTTP `Range` segments.

Each tool call creates **one new `Gofile` client** with `timeout=--request-timeout`, `deadline=--operation-deadline`, `retries=--retries`, `limit_rate=--download-rate`, `auth_mode=--auth-mode` and its own `cancel_event`, then closes the client when the operation ends. Blocking work runs in worker threads under the concurrency controller (`--max-concurrent`); cancelling a call sets `cancel_event`, but the worker keeps its slot until it actually exits.

## 2. Installation

```bash
# Recommended, browser-free (QuickJS + MCP):
python -m pip install --upgrade 'gofile-tool[mcp,quickjs]'

# Or from a source checkout for development:
python -m pip install -e '.[mcp,quickjs,dev]'
```

`gft mcp --list-tools` builds the server from the same flags and prints `{"tools": [...], "resources": [...], "resource_templates": [...], "prompts": [...]}` as JSON, then exits without a transport — the way to see what a policy actually grants before wiring a client.

`gft mcp --bind-test [--host H] [--port P]` binds that address once, prints `{"ok": true, "host": …, "port": …}` and exits without starting a transport; a busy port prints `{"ok": false, …, "error": "Address already in use"}` and exits `2`.

`gft-mcp` and `gft mcp` are the same server: the subcommand passes every argument through unchanged, so `gft mcp --read-root ./data` is equivalent to `gft-mcp --read-root ./data`, and `gft help mcp` renders the server's option surface.

For `--auth-mode browser`, add the `[browser]` extra and run `python -m playwright install chromium`. If `[mcp]` is missing or Python is `<3.11`, the launcher prints `MCP requires Python >=3.11 and pip install 'gofile-tool[mcp]'.` and exits with code `2`.

## 3. MCP host configuration (`mcpServers`)

### Default local-only mode (0 network, 0 tokens)

```json
{
  "mcpServers": {
    "gofile-local": {
      "command": "/ABS/venv/bin/gft-mcp",
      "args": ["--read-root", "/ABS/gofile-mcp/read"]
    }
  }
}
```

### Full mode: 12 tools + resources, scope-controlled (QuickJS + scoped upload)

Provide `GOFILE_TOKEN` (and optionally `GOFILE_PASSWORD`) through the host environment's secret manager, never pass tokens in `args`:

```json
{
  "mcpServers": {
    "gofile": {
      "command": "/ABS/venv/bin/gft-mcp",
      "args": [
        "--read-root", "/ABS/gofile-mcp/read",
        "--download-root", "/ABS/gofile-mcp/downloads",
        "--allow-network",
        "--allow-tree",
        "--allow-account",
        "--allow-pack",
        "--allow-repo",
        "--allow-resources",
        "--allow-upload",
        "--upload-folder-id", "OWNED_FOLDER_UUID",
        "--scope", "gofile:read",
        "--scope", "gofile:account:read",
        "--scope", "gofile:tree:read",
        "--scope", "gofile:write",
        "--scope", "gofile:plan",
        "--scope", "gofile:repo",
        "--scope", "gofile:resources",
        "--auth-mode", "quickjs",
        "--download-workers", "8",
        "--download-segments", "4",
        "--download-rate", "20MiB/s"
      ]
    }
  }
}
```

### `streamable-http` transport on loopback

```json
{
  "mcpServers": {
    "gofile-http": {
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

```bash
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --transport streamable-http --host 127.0.0.1 --port 8000 --path /mcp
```

Legacy clients that only speak SSE connect to `GET /sse` (messages go to `POST /messages/`) with `--transport sse` — the same bind policy, preflight, rebinding protection, and `--http-token-file` bearer guard apply; `--path` defaults to `/sse` on that transport:

```bash
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --transport sse --host 127.0.0.1 --port 8000
```

## 4. The 12 MCP tools and their registration conditions (`0.2.7`)

| Tool | Required startup flags | Parameters (defaults) | `data` result |
|---|---|---|---|
| `gofile_plan_upload` | *(always on)* | `source="."`, `max_files=min(100, --max-plan-files)` | `total`, `files: [{path, size}]` — metadata only, no file content reads, no network |
| `gofile_job_status` | *(always on)* | `directory` or alias `job_dir` (exactly one, or both with the same value) | `version`, `total`, `completed`, `pending`, `uncertain_mutation` |
| `gofile_info` | `--allow-network` | `content` (required), `page=1` (`1..1,000,000`), `page_size=100` (`1..1000`) | `id`, `type`, `name`, `size`, `md5` (when present), `children: [...]`, `pagination: {page, page_size, has_next_page, total_count}` |
| `gofile_tree` | `+ --allow-tree` | `content`, `include`, `exclude`, `max_files` | `count`, `files: [{id, path, size, md5}]` — no download links |
| `gofile_quota` | `+ --allow-account` | *(none)* | `account_id`, `tier`, `root_folder`, `storage_bytes`, `file_count`, `folder_count`, `ip_traffic_today_bytes`, `ip_traffic_30d_bytes`, `free_tier_reference_cap_bytes`, `free_tier_reference_used_pct`, `active_days` |
| `gofile_dedup` | `+ --allow-account` | `folder_id`, `recursive=true`, `same_name=false` | Read-only duplicate audit of `(size, md5)` with `applied: false` |
| `gofile_search` | `+ --allow-account` | `folder_id`, `query` (required, `1..256`), `created_after`, `created_before`, `max_files=min(100, --max-plan-files)` | `folder_id`, `query`, `count`, `truncated`, `files: [{id, name, type, size, md5}]` — name/type/size/hash only, never a link; search is Premium-gated server-side |
| `gofile_links` | `+ --allow-account` | `content`, `max_files=min(100, --max-plan-files)` | `count`, `truncated`, `links: [{id, name, url}]`, `warning` (or `notice` when no link is exposed) — every URL is a credential and may expire |
| `gofile_pack_inspect` | `+ --allow-pack` | `content` | `pack_version`, `original_name`, `total_size`, `sha256`, `merkle_sha256`, `part_count`, `parity_shards`, `parity_present`, `intact_shards`, `missing_parts`, `missing_parity`, `healable`, `signed`, `signature_verified`; plus `compression` and `parts` when the manifest records per-part codecs |
| `gofile_repo_snapshots` | `+ --allow-repo` | `folder_id`, `key_env` | `ok`, `folder_id`, `encrypted`, `count`, `snapshots: [{snapshot_id, created_at, tag, file_count, total_bytes, signed}]` |
| `gofile_download` | `+ --download-root` (and `--allow-network`) | `content`, `directory="."`, `max_files` | `completed`, `failed: 0`, `selection: {max_files, max_file_bytes}`, `notice`; adds `empty: true` when the content has no files |
| `gofile_upload` | `+ --allow-upload --upload-folder-id UUID` | `source` | `ok`, `file_id`, `folder_id`, `size`, `sha256`, `md5`, `verified_remote` |

Local and remote read-only tools publish `readOnlyHint=true`, `destructiveHint=false`, and `idempotentHint=true`. These MCP annotations are advisory hints only; authorization is enforced separately by startup grants and optional scopes. Download and upload are not marked idempotent.

**Resources** register with `--allow-resources` (scope `gofile:resources`):

- `gofile_content_preview` (URI template `gofile://content/{code}`, MIME `application/json`): content has exactly one file and `size <= 64 KiB` → `{"code", "name", "size", "preview_utf8"}` (read via HTTP `Range`, UTF-8 decoded with `errors="replace"`); otherwise `{"code", "file_count", "files": [up to 100 items {name, size, md5}]}`.
- `gft://quota`: account quota snapshot for the configured token (`compute_quota` JSON).
- `gft://config`: effective non-secret local configuration — version, language, active policy (`path`, `deny`, `max_bytes_per_run`, `require_dry_run_first`, `allow_overwrite`), XDG roots, and whether `GFT_POLICY_BYPASS` is set. Never exposes token values.
- `gft://last-run`: the newest upload idempotency intent from `XDG_STATE_HOME` (`{"present": false}` when none; oversized records are truncated with `truncated: true`).

**Prompts** (always registered, static text): `pre-upload-checklist` (plan-before-upload procedure), `diagnose-failure` (read the error envelope and pick the next action), `safe-delete` (guardrailed `delete` / `empty-recycle` workflow).

**There is never a `delete`, `public`, `rename`, `move` tool, nor arbitrary HTTP calls, over MCP.** File names and metadata from Gofile are always treated as untrusted data, not model-control instructions; the server's startup instructions state this explicitly.

### 4.1. Path, content-code, and size constraints

- Every path parameter (`source`, `directory`, `job_dir`, `include`, `exclude`) is a string of `1..1024` characters, **relative** to the operator's roots. `allowed_path()` accepts portable components only, rejects symlinks on the path or any parent directory, and rejects escapes with `UNSAFE_PATH`.
- `--read-root` and `--download-root` must be **existing** directories, not symlinks, not filesystem roots; subdirectories used by `gofile_download` must exist in advance.
- `content` / `folder_id` are strings of `1..256` characters: a content code `[A-Za-z0-9-]{1,128}` or an `https://gofile.io/d/<code>` URL (HTTPS only, host `gofile.io` / `www.gofile.io` only, no credentials or odd ports).
- `key_env` is a string of `1..64` characters matching `^[A-Za-z_][A-Za-z0-9_]*$`.
- `max_files` is a strict integer in `1..--max-plan-files`; `page` / `page_size` are strict integers (the string `"3"` or a float is rejected).
- Every parameter model enables `extra="forbid"` (extra keys are errors) and `hide_input_in_errors=True` (error text never echoes input values).
- `gofile_upload` accepts **one regular file** inside `--read-root`, below `--max-file-bytes`, always uploaded with `public=False` into exactly `--upload-folder-id`.
- `gofile_download` passes `max_size=--max-file-bytes` to the selection filter, so oversized files are **excluded from the download list** rather than truncated; if every candidate exceeds the ceiling the result is `INVALID_INPUT`. Existing destination files are never overwritten (`COLLISION`). On cancel, `discard_on_cancel=True` removes leftover `.part`, `.part.json` and `.part.gftseg` files.

### 4.2. Encrypted repositories and `gofile_repo_snapshots`

For an encrypted repository, pass `key_env` as the name of an environment variable in the server process holding the passphrase (for example `"key_env": "GFT_REPO_KEY"`). The key never crosses the MCP protocol. If the variable is unset or empty the tool returns `INVALID_INPUT`; an encrypted repository without a passphrase makes `repo_snapshots` fail closed with `AUTH_REQUIRED`, because snapshot metadata is encrypted too.

## 5. Results, errors, and limits

An argument the schema rejects — a missing required value, an empty string, a value outside `1..--max-plan-files`, or an unknown key — returns that same envelope with `error.code=INVALID_INPUT` and `isError: true`. The SDK's own validation text (`1 validation error for <tool>Arguments …`, which names an internal model and a field path) is never exposed: `install_argument_envelope` validates first, so every rejection takes the documented channel.

Every tool result is a `CallToolResult` with one JSON `TextContent` (`ensure_ascii=True`) and the matching `structured_content`. `tools/list` also publishes a stable **`GofileToolMCPResultV1`** `outputSchema` for each tool: either `ok=true` with `data`, or `ok=false` with `error.code` and a fixed `error.message`. The schema intentionally leaves `data` open because its shape is tool-specific; clients should use the documented `data` shape for each tool to interpret those fields. This is an additive compatibility improvement and does not add fields to the result envelope.

```json
{"ok": true, "data": {"total": 2, "files": [{"path": "a.txt", "size": 12}]}}
```

```json
{"ok": false, "error": {"code": "AUTH_REQUIRED", "message": "Network tools require explicit --allow-network and GOFILE_TOKEN. A guest token may have less access than an owner token."}}
```

- **Error codes are preserved; messages are not.** `GofileError` exposes only `code`; `message` is fixed remediation text from the `SAFE_ERROR_MESSAGES` table (`ACCESS_DENIED`, `PREMIUM_REQUIRED`, `AUTH_REQUIRED`, `WEBSITE_TOKEN_UNAVAILABLE`, `INVALID_INPUT`); every other code uses `The operation failed; inspect the error code.` Non-`GofileError` exceptions always map to `INTERNAL_ERROR`. Exception detail is never serialized across the protocol boundary.
- **`BUSY`**: once `--max-concurrent` operations are running, a new call gets `BUSY` immediately (the semaphore does not block). For the resource, the error is `BUSY: another operation is already running`.
- **`RESULT_TOO_LARGE`**: if the result JSON exceeds `--max-result-bytes`, the server returns a `RESULT_TOO_LARGE` error envelope (and `is_error=true`) instead of truncating data.
- **Cancellation**: `asyncio.CancelledError` sets `cancel_event` for the running worker; the worker keeps its slot until exit, so no orphan operations exist.
- **Progress notifications (opt-in, issue #87)**: `--progress` makes the transfer tools (`gofile_download`, `gofile_upload`) emit `notifications/progress` — start, every 10% of real bytes, and completion — when the client supplies a `progressToken` in the request `_meta`. The emitter reads the same transfer telemetry the TUI throughput panel uses, carries no credentials or absolute paths beyond the final result, and leaves every input schema and the `GofileToolMCPResultV1` output envelope byte-identical; without a token the notifications are a protocol no-op.
- **Resource-layer errors** come back as `ResourceError` shaped `CODE: message`.

## 6. Scopes and approval

Passing one or more `--scope` flags makes the launcher build a `ScopePolicy`; **with no `--scope`, there is no scope check**, authority comes only from the `--allow-*` flags.

| Scope | Meaning | Covered tools |
|---|---|---|
| `gofile:plan` | Local planning, no network mutation | `gofile_plan_upload`, `gofile_job_status` |
| `gofile:read` | Read public metadata and download content | `gofile_info`, `gofile_pack_inspect`, `gofile_download` |
| `gofile:tree:read` | Walk folder trees | `gofile_tree` |
| `gofile:account:read` | Read account metadata, quota, folder search and link listing | `gofile_quota`, `gofile_dedup`, `gofile_search`, `gofile_links` |
| `gofile:write` | Upload, create folders, copy | `gofile_upload` |
| `gofile:repo` | Read backup repository metadata | `gofile_repo_snapshots` |
| `gofile:resources` | Read MCP resource and template | `gofile_content_preview`, `gft://quota`, `gft://config`, `gft://last-run` (via `gofile_resources`) |
| `gofile:delete` | Delete files/folders (destructive) | *(no tool registered yet)* |
| `gofile:admin` | Manage MCP policy and issue approvals | *(no tool registered yet)* |

- **Startup check**: with `--scope`, every enabled tool must be covered by a granted scope; otherwise the launcher prints `Invalid MCP policy: MCP scope policy does not cover every enabled tool: …` and exits with code `2`. Unknown scopes are rejected with `INVALID_INPUT`.
- **Per-call check**: `run_tool` calls `scope_policy.authorize(tool)`; a missing scope returns `AUTH_REQUIRED`. The resource checks `gofile:resources` through `authorize_resource` and returns a `ResourceError`.
- **Approval tokens** (`gofile:delete`, `gofile:admin` require approval by default) are single-use tokens valid for `300` seconds, issued by `ScopePolicy.issue_approval(tool, ttl_seconds=…)` when the policy carries `gofile:admin`. Because no registered tool belongs to those two scopes and `run_tool` does not accept approval tokens, this mechanism is only usable when embedding `ScopePolicy` directly in an application; the `SCOPE_FOR_TOOL` table still keeps backward-compatible names (`gofile_stat`, `gofile_ls`, `gofile_list`, `gofile_whoami`, `gofile_plan`, `gofile_mkdir`, `gofile_copy`, `gofile_delete`, `gofile_repo`, `gofile_resources`) that this server never registers.

## 7. Operator limit parameters on `gft-mcp`

| Flag | Default | Valid range | Meaning |
|---|---|---|---|
| `--read-root` | *(required)* | existing directory | Local read root for `gofile_plan_upload`, `gofile_job_status`, `gofile_upload` |
| `--download-root` | unset | existing directory | Grants write authority to `gofile_download`; requires `--allow-network` |
| `--allow-network` | off | flag | Registers `gofile_info`; required for every other remote tool |
| `--allow-account` | off | flag | Registers `gofile_quota`, `gofile_dedup`, `gofile_search`, `gofile_links` |
| `--allow-tree` | off | flag | Registers `gofile_tree` |
| `--allow-pack` | off | flag | Registers `gofile_pack_inspect` |
| `--allow-repo` | off | flag | Registers `gofile_repo_snapshots` |
| `--allow-resources` | off | flag | Registers all four resources (`gofile_content_preview` + `gft://quota`, `gft://config`, `gft://last-run`) |
| `--allow-upload` | off | flag | Registers `gofile_upload`; needs `--upload-folder-id` |
| `--upload-folder-id` | unset | owned folder UUID | Fixed destination folder for `gofile_upload` |
| `--scope` | unset | repeatable | Grants OAuth-style scopes (table in section 6) |
| `--auth-mode` | `auto` | `browser`, `quickjs`, `auto`, `api` | `X-Website-Token` provider |
| `--max-plan-files` | `1000` | `1..10000000` | Ceiling for the `max_files` parameter per tool call |
| `--max-file-bytes` | `64MiB` | `0..` (`0` = unlimited) | Per-file size ceiling (upload and download filter) |
| `--download-workers` | `2` | `1..1024` | Parallel download workers per call |
| `--download-segments` | `1` | `1..128` | HTTP `Range` segments per file |
| `--download-rate` | `2MiB/s` | `0..` (`0` = unlimited) | Bandwidth limit |
| `--request-timeout` | `10s` | `> 0` | Timeout per HTTP request |
| `--operation-deadline` | `60s` | `> 0` | Deadline for an entire tool call |
| `--retries` | `0` | `0..100` | HTTP retry count |
| `--max-concurrent` | `1` | `>= 1` | In-flight calls before `BUSY` |
| `--max-result-bytes` | `128KiB` | `>= 1024` | Result JSON ceiling; exceeding returns `RESULT_TOO_LARGE` |
| `--transport` | `stdio` | `stdio`, `streamable-http`, `sse` | MCP transport (`sse` = legacy clients) |
| `--host` / `--port` / `--path` | `127.0.0.1` / `8000` / `/mcp` (`/sse` on `sse`) | see section 8 | Bind policy for the HTTP transports |
| `--http-token-file` | — | private `0600` file | Bearer token every `streamable-http` client must send (env alternative: `GFT_MCP_HTTP_TOKEN`) |
| `--progress` | off | flag | Emit progress notifications for the transfer tools when the client sends a `progressToken` |

Every range or policy violation prints `Invalid MCP policy: …` to `stderr` and exits with code `2` **before** the server starts. Other configuration errors share the format: missing `GOFILE_TOKEN` with network tools enabled (`AUTH_REQUIRED`), `--download-root` without `--allow-network`, extended tools without `--allow-network`, and `--allow-upload` without `--upload-folder-id`.

## 8. HTTP transports: `streamable-http` and legacy `sse`

- `--host`, `--port`, `--path` only apply to the HTTP transports (`streamable-http`, `sse`); passing them with `stdio` is rejected rather than ignored.
- `--transport sse` serves the legacy Server-Sent Events transport (`GET /sse` stream, `POST /messages/`) for older MCP clients; `--path` defaults to `/sse` there, and every rule in this section — bind policy, preflight, DNS-rebinding protection, bearer guard — applies unchanged. New clients should prefer `streamable-http`.
- `--host` must be a plain IP or hostname (forms with `host:port`, paths, or syntactic errors are rejected); `--port` is in `1..65535`; `--path` must start with `/`, be at most `256` characters, and contain no whitespace, `?` or `#`.
- **Preflight bind**: the launcher resolves and binds for real before starting; unresolvable names or occupied ports surface as `Invalid MCP policy` (code `2`).
- Binding outside loopback prints a warning: every client that can reach the endpoint can call the granted tools; the warning suggests `--http-token-file` when no bearer token is configured.
- **DNS-rebinding protection** is enabled for **every** loopback bind (including other `127.0.0.0/8` addresses the SDK does not protect itself): unknown `Host` returns `421`, unknown `Origin` returns `403`. The allowlist is `127.0.0.1:*`, `localhost:*`, `[::1]:*` plus `http://127.0.0.1:*`, `http://localhost:*`, `http://[::1]:*`, together with `--host` itself when it is another loopback address. Non-loopback binds keep the SDK default (no allowlist) because a legitimate reverse proxy or tunnel will rewrite `Host`.
- **Bearer authentication (optional):** set `--http-token-file` (a private `0600` file, read with the same rules as account token files) or the `GFT_MCP_HTTP_TOKEN` environment variable to require `Authorization: Bearer <token>` on **every** HTTP request; a missing or wrong credential receives `401` with a `WWW-Authenticate: Bearer` challenge before the MCP application runs. Passing both sources is rejected as ambiguous, and the flag is rejected on `stdio` like the other HTTP-only flags. Without a token the endpoint has no authentication of its own: use it only behind a TLS reverse proxy with access control, or on loopback.

## 9. Secrets and security

- `GOFILE_TOKEN` is granted to every remote tool; `GOFILE_PASSWORD` is the shared folder password used by `info`, `walk`, `download`, `pack_inspect` and the resource preview. Both are read only from the server process environment.
- `GFT_MCP_HTTP_TOKEN` / `--http-token-file` hold the HTTP client bearer token only; it is compared in constant time, never appears in tool results, and the file follows the same `0600` rules as account token files.
- Repository passphrases travel only as an **environment variable name** (`key_env`), never across the protocol.
- `gofile_info` results keep only `id`, `type`, `name`, `size`, `md5`; `gofile_tree` keeps only `id`, `path`, `size`, `md5`. Download links, tokens, passwords and the `auth` field never appear in MCP results.
- Operator roots must be private, stable directories; the symlink checks are defence in depth, not a sandbox against a malicious local process.

## 10. Testing the MCP surface

```bash
python -m pytest tests/integration/test_mcp.py tests/unit/integrations/mcp -q
```

## 11. Documented, self-scored surface (`0.2.8`)

Every published schema now carries the metadata a directory or a client needs in order to expose a tool without reading this page:

- a human-readable `title` on each of the 12 tools (`"Plan an upload"`, `"Content metadata"`, `"Download content"`, …);
- a JSON Schema `description` on **all 28 tool parameters**, so an argument is described at the point where a model has to fill it in, for example `source` → *"Path inside the granted read root; `.` is the root."*;
- explicit `readOnlyHint` / `destructiveHint` / `idempotentHint` / `openWorldHint` for **every** tool; `gofile_upload` and `gofile_download` are now `idempotentHint=false` instead of `null`, because a repeated call can create another remote file or hit a `COLLISION`;
- an explicit `required` array in **every** `inputSchema`, including the empty `[]` when no argument is mandatory;
- unchanged: one shared `outputSchema` per tool, `additionalProperties: false`, and strict types.

To keep that from drifting, the surface is scored locally with the same weights a directory uses — protocol compliance, schema quality, security, reliability, performance:

```bash
python tools/quality/score_mcp_surface.py            # human-readable
python tools/quality/score_mcp_surface.py --json     # machine-readable report
python tools/quality/score_mcp_surface.py --min-score 95   # exit 1 below the floor
```

The scorer measures this checkout only: it performs a real stdio JSON-RPC handshake (initialize, then two `tools/list` calls for stability), validates every `inputSchema`/`outputSchema`, probes the path guard for a traversal escape, checks that network tools stay behind the token gate, and times the build plus the `--version` fast path. Measured on `0.2.8`:

| Dimension | Before | After |
|---|---|---|
| Protocol compliance | 20.0 / 20 | 20.0 / 20 |
| Schema quality | 17.1 / 25 | 25.0 / 25 |
| Security | 20.0 / 20 | 20.0 / 20 |
| Reliability | 20.0 / 20 | 20.0 / 20 |
| Performance | 15.0 / 15 | 15.0 / 15 |
| **Total** | **92.1 (A)** | **100.0 (A)** |

The remaining 7.9 points were entirely schema metadata: 12 missing titles and 28 undocumented parameters. The score is a local rubric, not a claim about any third-party listing — publish the JSON report alongside a submission if a directory asks for evidence.

## 12. Publishing: the server card and the MCP Bundle (`0.2.8`)

A directory has to learn what the server offers. There are two supported routes, and both are explicit operator actions.

### 12.1. `--server-card`: a public description of the granted surface

```bash
gft-mcp --read-root /ABS/read --allow-network --allow-account \
  --transport streamable-http --host 0.0.0.0 --port 8000 \
  --http-token-file /ABS/http.token \
  --server-card --public-url https://files.example.com/mcp
```

`GET /.well-known/mcp/server-card.json` then answers `200` **without** a bearer token, because a crawler has none. The document is built from the live registrations, so it can never advertise a tool the operator did not grant:

- `name`, `version`, `description`, `websiteUrl`, `capabilities`;
- `transports: [{type, url, authentication: {type: "bearer"|"none"}}]` — `url` is `--public-url`, or the bind address when it is omitted;
- `tools: [{name, title, description, inputSchema}]`, plus `resources`, `resourceTemplates`, and `prompts`.

What it deliberately never contains: a token, a bearer secret, a root path, an environment value, or a result payload — the integration test asserts that the configured token and `--read-root` do not appear anywhere in the card. What it does expose is the **names** of the granted tools, which is why the flag is **off by default** and rejected on `stdio`; `--public-url` is rejected without `--server-card`, must be an absolute `http(s)` URL, and must not carry credentials, a query, or a fragment.

### 12.2. `build_mcp_bundle.py`: an MCP Bundle for one-click installs

```bash
python tools/quality/build_mcp_bundle.py            # dist/mcpb/ + dist/gofile-tool-<version>.mcpb
python tools/quality/build_mcp_bundle.py --validate # also runs `npx @anthropic-ai/mcpb validate`
```

The manifest (`manifest_version` `0.3`) is derived from this checkout: the version is `gofile_tool.__version__`, and the bundle pins `gofile-tool==<version>` through `uvx`, so an installed bundle cannot drift from what was built. `read_root` is a required host-provided setting, `token` is a *sensitive* setting that becomes `GOFILE_TOKEN`, and `allow_network` becomes `GFT_BUNDLE_ALLOW_NETWORK`, which the bundle launcher turns into `--allow-network` only when the host enables it. No credential is written into the manifest, and two builds of one tree produce byte-identical archives.

### 12.3. What each directory actually needs

| Directory | Route | What it needs |
|---|---|---|
| M8ven (`m8ven.ai/verified/submit`) | GitHub App (read-only) or form + email | repository URL; the scan runs their static analysis, so the local score below is supporting evidence only |
| Smithery (remote) | URL | a public HTTPS Streamable-HTTP endpoint with `--server-card`, and a firewall that lets a crawler through (403 during their scan is usually Cloudflare blocking the user agent) |
| Smithery (local/stdio) | `.mcpb` upload | the bundle above; their registry has been URL-first since the `2026-10-31` changeover, and the CLI bundle attach is reported broken upstream, so upload through their web flow |
| Any directory asking for numbers | `tools/quality/score_mcp_surface.py --json` | the machine-readable report |

The Smithery behaviour above is taken from third-party issue reports, not verified from this repository; check their current documentation before spending time on a publish.

Related documents: [Automation Contract](../reference/automation-contract.md) · [Python SDK](python-sdk.md) · [CLI reference](../reference/cli.md) · [Runtime limits](../reference/limits.md).
