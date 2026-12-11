# Automation contract v1 (`0.2.3`)

Always request `--json` in scripts and agents (except `stream-download` to `stdout`, which intentionally streams raw binary file payload bytes to `stdout`), and inspect **both** the process exit code and `ok`.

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

- `schema_version` is `"1"` across `0.2.x` (`0.2.3`).
- `info` preserves Gofile's `{status, data, metadata}` payload under `data.data`; `download` places per-file records under `data.files`; `batch` places per-target summaries under `data.jobs`.
- `warnings` is a `list[str]` and may be non-empty (e.g., withheld worker stderr notice, `--dry-run` token-export skip, size-only verification notice, experimental `restore`/`empty-recycle` endpoint warnings).
- `error.message` and `warnings` localize according to `--lang {en,vi}` / `GFT_LANG`, whereas `error.code`, `http_status`, `api_status`, exit codes, and `data` keys **never** change across languages. Always branch on `error.code`.

## 2. Deterministic Exit Codes

| Exit | Error Codes | Meaning |
|---:|---|---|
| `0` | *(none)* | Operation succeeded (`ok: true`) |
| `2` | `INVALID_INPUT`, `UNSAFE_PATH`, `COLLISION` | Bad arguments, symlink/traversal/permission violation, or existing target collision |
| `3` | `AUTH_REQUIRED`, `ACCESS_DENIED`, `NOT_FOUND`, `PREMIUM_REQUIRED`, `PASSWORD_REQUIRED`, `WEBSITE_TOKEN_UNAVAILABLE` | Missing/rejected credentials, missing content, tier gate, or missing signing runtime |
| `4` | `NETWORK_ERROR`, `RATE_LIMIT`, `DEADLINE`, `BUSY` | Connectivity failure, HTTP 429 exhaustion, deadline reached, or active lock |
| `5` | `PARTIAL_FAILURE`, `INTEGRITY_ERROR`, `BUDGET_EXCEEDED`, `INSUFFICIENT_SPACE` | Per-file failure, SHA-256/MD5/GCM mismatch, or check budget/space cap |
| `6` | `SCHEMA_ERROR`, `API_ERROR`, `FILESYSTEM_ERROR`, `WORKER_ERROR`, `INTERNAL_ERROR` | Malformed upstream payload, local I/O failure, or worker crash |
| `130` | `CANCELLED` | Interrupted via `SIGINT` / `SIGTERM` |

`retryable: true` is diagnostic metadata for idempotent reads — it is **never** a license to blindly replay uploads, folder creations, or deletions without checking remote state or running `gft job-reconcile`.

## 3. Provider Status Allowlist

To prevent reflecting untrusted or secret-bearing proxy/server strings in error envelopes, `decode_response` preserves `api_status` **only** for this verified allowlist:

`ok`, `error-rateLimit`, `error-notPremium`, `error-token`, `error-wrongToken`, `error-accountId`, `error-notFound`, `error-notOwner`, `error-owner`, `error-limits`.

Any unrecognized status string sets `api_status` to `null`. HTTP `401`/`403` with `error-notPremium` maps to `ACCESS_DENIED` because Gofile may return it for nonexistent or unauthorized IDs; `PREMIUM_REQUIRED` is reserved for unambiguous tier gates.

## 4. Python SDK v2, Durable Journals, Queue & MCP Boundaries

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

- **SDK exceptions**: `str(error)` is always English; `error.as_dict()["message"]` honors `i18n.set_language(...)`.
- **Upload journals (`json` & `sqlite`)**: `upload --recursive` supports up to `10,000,000` files via `state.part.json` (`<=512 MiB`) or `state.sqlite3` (O(1) SQLite WAL). Interrupted `inflight` mutations are reconciled via `gft job-reconcile --job-dir DIR --apply`.
- **Separate schemas**: `gft` CLI (`schema_version: "1"`), `gft queue` (`queue_schema_version: 1`), and `gft-mcp` (MCP JSON-RPC `CallToolResult`) are distinct protocol contracts.
- **Frontend & presentation**: `commands`, `examples`, `profile`, and `skill` emit the v1 CLI envelope (`--theme`, `--width 40..1000`, `--rows 1..100000`, and `--compact` affect Rich TTY rendering only, never JSON output).
