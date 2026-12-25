# Python SDK (`0.2.4` baseline + audit worktree): `Gofile`, `AsyncGofile`, `TokenPool`, and `GofileError`

The public facade is `from gofile_tool import Gofile, GofileError, TokenPool, __version__` (exactly `gofile_tool.__all__`); `AsyncGofile` is exported from the same group. The core supports **Python 3.11+**; `import gofile_tool` is fully lazy and performs no network call or subprocess. The package ships the PEP 561 marker (`py.typed`) so type checkers pick up the annotations.

> **Note on the names "SDK v2" / "SDK v3".** Older documents and `examples/sdk_v2_workflows.py` call the typed facade "SDK v2"; the current source (`src/gofile_tool/client/__init__.py`) calls the same API "SDK v3" after adding `AsyncGofile`, typed methods, protocol gateways, and the FastCDC repository. These are two names for **one API**, there is no compatibility change between them.

## 1. Installation and extras

```bash
python -m pip install 'gofile-tool[quickjs,crypto,http2]'
gft --version
gft doctor --local --json
```

| Extra | Library | Needed for |
|---|---|---|
| *(base)* | `requests`, `PySocks`, `requests-toolbelt`, `rich`, `defusedxml` | Every sync method, `--auth-mode api`, offline planning |
| `[quickjs]` | `quickjs` | `auth_mode="quickjs"` / `"auto"` (executes the site script in ~80 ms, no browser) |
| `[browser]` | `playwright` | `auth_mode="browser"` (needs `python -m playwright install chromium`) |
| `[crypto]` | `cryptography>=51.0.1` | `transfers.crypto` (`GFTENC01`/`GFTENC02`), `transfers.envelope` (`GFTENC03`), Ed25519 signing |
| `[http2]` | `httpx[http2]` | The HTTP/2 path of `AsyncGofile` |
| `[zstd]` | `zstandard` | Seekable `.tar.zst` archives and `.gftidx` |
| `[keyring]` | `keyring` | `keyring_account` (token in the OS keyring) |
| `[mcp]` | `mcp>=2.4,<2.5` (Python `>=3.11`) | `gft-mcp` (not required for the SDK) |

## 2. Constructing `Gofile`: full parameter table

```python
import os
from gofile_tool import Gofile, GofileError, TokenPool

pool = TokenPool([t for t in [os.environ.get("GOFILE_TOKEN")] if t])


def on_bytes(chunk_bytes: int, cumulative_bytes: int) -> None:
    pass  # update your application's progress bar / log


try:
    with Gofile(
        token_pool=pool,
        auth_mode="auto",  # prefers QuickJS (~80 ms) -> Browser
        upload_region="fastest",  # pick the lowest-latency upload cluster
        timeout=30,
        deadline=600,
        retries=3,  # 0..100
        limit_rate=50 * 1024 * 1024,
        progress_callback=on_bytes,
    ) as client:
        quota = client.quota()
        files = client.download("CONTENT_ID", "downloads", workers=16, segments=8)
        failed = [item for item in files if not item.get("ok")]
except GofileError as error:
    safe_code = error.code
    localized = error.as_dict()["message"]
```

| Parameter | Default | Meaning and constraints |
|---|---|---|
| `token` | `None` | Explicit account token; highest precedence during token resolution. |
| `use_tor` | `False` | Kept for compatibility only: `True` is always rejected with `INVALID_INPUT` (automatic Tor management was removed; use `proxy`). |
| `verbose` | `False` | Stored on the client; does not change output. |
| `proxy` | `None` | Single proxy for control and data; when `None`, reads `GOFILE_PROXY`. Must carry a scheme (`http`, `https`, `socks5`, `socks5h`), host, and explicit port. |
| `proxy_prefix` | `None` | HTTPS URL prefix of a trusted reverse proxy; when `None`, reads `GOFILE_PROXY_PREFIX`. The prefix takes full Gofile URLs appended after its path; the proxy sees the request and the bearer token. |
| `ca_bundle` | `None` | Path to a private PEM CA bundle; when `None`, reads `REQUESTS_CA_BUNDLE` then `CURL_CA_BUNDLE`. TLS verification stays on; `browser` auth mode does not support private bundles. |
| `timeout` | `30` | Timeout per HTTP request (seconds); must be a positive finite number. |
| `retries` | `2` | Retry count `0..100`; applies to GETs and — with `retry_guest=True` — to `POST /accounts`. |
| `deadline` | `300` | Time budget for the whole operation (seconds); must be positive and finite. |
| `provider` | `None` | Custom `X-Website-Token` provider (protocol `get(token, timeout=...)`); when passed, `auth_mode` is not used to build a provider. |
| `auth_mode` | `"auto"` | `browser`, `quickjs`, `auto`, `api`; anything else raises `INVALID_INPUT`. |
| `browser_sandbox` | `True` | Keeps Chromium's OS sandbox for `auth_mode="browser"`. |
| `token_callback` | `None` | `Callable[[str], None]` invoked with the new token right after `new_account()` creates a guest. |
| `limit_rate` | `0` | Bandwidth limit (bytes/second); `0` is unlimited. |
| `cancel_event` | `None` | Object with `is_set()` (e.g. `threading.Event`) to cancel cooperatively across chunks, the rate limiter, and retries. |
| `upload_region` | `"auto"` | `auto`, `fastest`, `eu-par`, `na-phx`, `na-nyc`, `ap-sgp`, `ap-hkg`, `ap-tyo`, `ap-syd`, `sa-sao`. |
| `token_pool` | `None` | A `TokenPool` or iterable of tokens; the client rotates on HTTP `429`. |
| `progress_callback` | `None` | `Callable[[int, int], None]` receiving `(chunk_bytes, cumulative_bytes)`. |
| `adaptive_rate` | `False` | Enables the AIMD controller for request pacing and transfer windows. |
| `keyring_account` | `None` | OS keyring entry (`service:account`, or `account` → `gofile-tool:account`); consulted only when no other token exists. |
| `retry_guest` | `False` | Allows retrying guest creation after retryable errors (may create extra guest accounts). |
| `strict_names` | `False` | Unsafe remote names raise `UNSAFE_PATH` instead of being skipped with a warning (max 20 warnings per walk). |

`validate_transport_options` runs before any session or credential is touched: unknown upload region, `use_tor=True`, non-finite `timeout`/`deadline`, `retries` outside `0..100`, or an unknown `auth_mode` all raise `INVALID_INPUT`.

## 3. Tokens, `TokenPool`, keyring, and resource lifetime

- **Token resolution order** (`resolve_token`): explicit `token` → `token_pool.current()` → environment `GOFILE_TOKEN` → OS keyring entry `keyring_account`.
- **`TokenPool(tokens)`** is a thread-safe round-robin pool: `current()` returns the active token, `rotate(failed_token=None)` advances past the still-valid failed token (or rotates unconditionally when omitted), and the `tokens` property lists the pool.
- When a request hits `RATE_LIMIT` and the pool holds more than one token, `rotate_token()` swaps `Authorization` (and `X-Website-Token` when needed) and retries; a single-token pool returns `False`.
- **Context manager**: `with Gofile(...) as client:` calls `close()` on exit. `close()` closes the HTTP connection pool and clears resolved upload URLs; it never swallows the in-flight operation's error.
- **Connection pool**: `session()` returns a lease around a shared `requests.Session` used by every worker thread, with `HTTPAdapter(pool_connections=64, pool_maxsize=1024)` on both `http` and `https`. When `proxy` is set, `trust_env` is disabled so the proxy is exclusive.
- **Guest creation**: `new_account(*, end=None)` calls `POST /accounts`, stores `token` and `root`, then invokes `token_callback(token)`. If creation fails with a retryable error on the final attempt, the error is re-raised with `retryable=False` and the message "Guest account creation failed; an account may have been created." plus the note "No automatic replay was attempted." (or "N attempt(s) were made; one or more guest accounts may have been created." with `retry_guest=True`). A response without a token raises `SCHEMA_ERROR` with the same warning.
- **Uploads never replay blindly**: `upload()` resends only when nothing can have been stored (connection-phase timeout, or a retryable rejection such as HTTP `429`/`5xx`) within the `retries` budget. Network errors after bytes were sent (read timeout, reset, truncated body) raise `NETWORK_ERROR` with "completion is unknown" and are not resent automatically.

## 4. Full method table of `Gofile`

`Gofile` composes the mixins `ManagementMixin`, `DownloadMixin`, `UploadMixin`, `ContentMixin`, `Transport`, `ContentOps`, `SyncOps`, `PackOps`, `RepoOps`, `JobsOps`. Every method returns decoded JSON `dict`/`list` or raises `GofileError`.

### 4.1. Inspection, quota, and tree walking

| Method | Description |
|---|---|
| `info(code, page=1, page_size=100, password=None, *, _end=None, sort_field=None, sort_direction=None, content_filter=None, max_depth=None)` | Read one metadata page. `page_size` `1..1000`; `sort_field` ∈ `createTime`, `name`, `size`, `downloads`, `mimetype`; `sort_direction` ∈ `-1`, `1`; local `max_depth` capped `1..16` (matching the API snapshot read during the original audit; the upstream cap was not independently verified there or in this offline documentation review on `2026-12-19`); `walk`'s local traversal has its own `1024` ceiling. Listing options are valid only with `info`. |
| `walk(code, password=None, *, _end=None)` | Recursive walk over at most `1,000,000` pages and depth `1024`; returns a flat list of file records with relative paths. |
| `quota()` | Storage usage plus sliding 30-day `ipTraffic`. |
| `account()` | Account metadata (secret fields stripped). |
| `servers()` | List of Gofile storage servers currently advertised. |
| `search(folder_id, query, *, password=None, created_after=None, created_before=None)` | Search inside an owned folder. |
| `pack_inspect(code, *, password=None, verify_pubkey=None)` | Inspect a remote `.gftpack` manifest (version, shard count, parity, missing shards, self-healability, signature) without downloading data. |

### 4.2. Download and upload

| Method | Description |
|---|---|
| `download(code, outdir=".", workers=4, verify=True, password=None, *, segments=1, resume_segments=False, discard_on_cancel=False, dry_run=False, refresh_links=False, **selection)` | Download files or a folder into `outdir`; `workers` `1..1024`, `segments` `1..128` (HTTP `Range` via `os.pwrite`), `resume_segments` persists the `.part.gftseg` bitmap, `refresh_links` retries a once-rejected link once, `dry_run` only plans. `**selection` accepts `include`, `exclude`, `min_size`, `max_size`, `max_files`. Returns one record per file. |
| `upload(path, folder_id=None, public=False, timeout=None, *, _end=None, expected=None)` | Upload one local file with multipart streaming (`GuardedEncoder`, never buffers the whole file), hashing SHA-256 + MD5 before send and comparing size/MD5 with the remote. `expected` is a `(device, inode, size, mtime_ns, ctime_ns)` snapshot from the upload plan; a source that changes after planning raises `INTEGRITY_ERROR`. |
| `upload_tree(source, destination, job_dir, *, resume=False, workers=1, reconcile=False, journal_backend="json", **selection)` | Upload a directory tree with a durable journal (`json` or `sqlite`), up to `10,000,000` files and `1..256` workers. |
| `reconcile_job(job_dir, *, apply=False)` | Reconcile undecided `inflight` records against remote folder metadata; `apply=False` only reports. |

### 4.3. Streaming, archives, and packs

| Method | Description |
|---|---|
| `stream_upload(stream, name, *, folder_id=None, public=False, timeout=None)` | Stream a `BinaryIO` straight to Gofile (0 bytes of temp disk) with SHA-256 + MD5 verification. |
| `stream_download(code, sink, *, file_name=None, password=None, verify=True)` | Stream one file from Gofile into a `BinaryIO` with size + MD5 verification. |
| `archive_upload(source_dir, *, folder_id=None, archive_name=None, passphrase=None, chunk_size=None, workers=4, public=False, compression="gz", with_index=False, kdf="pbkdf2", recipient_pubkey=None, **selection)` | Pack a directory into `.tar.gz` / `.tar.zst` / `.tar.xz` / `.tar` and upload; `compression` accepts `gz`, `zst`, `xz`, `none` (aliases `gzip`, `zstd`). `with_index=True` is valid only with `compression="none"` or `"zst"` and never combined with encryption or `chunk_size` (otherwise `INVALID_INPUT`). |
| `archive_download(code, outdir=".", *, passphrase=None, private_key=None, password=None, workers=4, segments=1, overwrite=False)` | Download and safely extract an archive through `SafeTarExtractor`. |
| `archive_extract_member(code, member, outdir=".", *, password=None)` | Extract exactly one file from a seekable `.tar.zst` archive with `.gftidx` over HTTP `Range`. |
| `pack_upload(source_path, *, folder_id=None, chunk_size=67108864, workers=4, public=False, parity_shards=0, sign_private_key=None, resume=True)` | Split a large file with `_SliceStream` (0 bytes of temp disk), optional Reed–Solomon parity, and manifest signing; `resume=True` re-verifies journaled parts from a previous run and only uploads the ones that changed (`resume=False` forces a fresh full upload). |
| `pack_download(code, outdir=".", *, workers=4, segments=1, password=None, direct_unpack=False, verify_pubkey=None)` | Download and reassemble a `.gftpack` folder with Merkle/SHA-256 checks; `direct_unpack` writes parallel straight into the destination file. |

### 4.4. Sync, watch, and lifecycle

| Method | Description |
|---|---|
| `sync_push(source_dir, folder_id, *, workers=4, dry_run=False, mirror=False, hash_cache=None, **selection)` | Incremental local → Gofile sync keyed on `(size, md5)`; `mirror=True` deletes remote orphans. |
| `sync_pull(remote_code, local_dir, *, workers=4, segments=1, password=None, dry_run=False)` | Incremental Gofile → local sync keyed on `(size, md5)`. |
| `sync_bidirectional(local_dir, folder_id, *, workers=4, segments=1, password=None, dry_run=False, hash_cache=None, **selection)` | Non-destructive two-way merge (remote-only files are kept). |
| `watch(local_dir, folder_id, *, interval=2.0, max_cycles=1, workers=4, hash_cache=None, on_error=None, **selection)` | Poll a local directory and push changes incrementally; `on_error` receives each exception. |
| `lifecycle_audit(folder_id, *, warn_within_seconds=604800, local_mirror=None)` | Audit expiry timing and local-mirror drift. |
| `lifecycle_keepalive(folder_id, *, extend_seconds=2592000)` | Extend the expiry of all content in the folder. |
| `lifecycle_heal(local_dir, folder_id, *, workers=4, hash_cache=None)` | Re-download local files that are missing or expired on the remote. |

### 4.5. FastCDC backup repository (`repo`)

| Method | Description |
|---|---|
| `repo_init(folder_id, *, encrypted=False)` | Initialise a block-level FastCDC backup repository inside `folder_id`. |
| `repo_backup(source_dir, folder_id, *, tag="", passphrase=None, sign_private_key=None, workers=4, **selection)` | Create a deduplicated snapshot of `source_dir`. |
| `repo_snapshots(folder_id, *, passphrase=None)` | List all snapshots; encrypted repositories need `passphrase` because snapshot metadata is encrypted too. |
| `repo_restore(folder_id, snapshot_id, outdir, *, passphrase=None, verify_pubkey=None, workers=4)` | Restore `snapshot_id` (or `"latest"`) into `outdir`. |
| `repo_check(folder_id, *, prune=False, passphrase=None)` | Verify block integrity and optionally prune unreferenced blocks. |

### 4.6. Owned-content management

| Method | Description |
|---|---|
| `new_account()` | Create a guest via `POST /accounts`, storing the token on the underlying sync client; runs in a thread, returns `True` when a token exists. |
| `create_account(email)` | Call `POST /accounts` to request a passwordless sign-in link; no owner token needed, the response is token-filtered and never auto-replayed. |
| `mkdir(parent_folder_id, name)` | Create a child folder. |
| `rename(content_id, new_name)` | Rename a folder or file. |
| `set_attribute(content_id, attribute, value, *, recursive=False, delete_after_expiry=None)` | Update a supported attribute: `name`, `public`, `password`, `expiry`, `tags`, `description`, `modTime`; only `expiry` accepts the boolean `delete_after_expiry`. |
| `set_public(content_id=None, code=None, parent_id=None, *, public=True)` | Make owned content public or private again. |
| `copy(contents_id, destination_folder_id, *, password=None)` | Copy content into the destination folder. |
| `move(contents_id, destination_folder_id)` | Move owned content (Premium on gofile.io). |
| `import_content(contents_id, *, password=None)` | Import shared content into the account. |
| `delete(*ids)` | Delete content IDs (owner token required). |
| `dedup(folder_id, *, recursive=True, same_name=False, apply=False)` | Audit (and batch-delete 500 IDs at a time with `apply=True`) duplicate files keyed on `(size, md5)`. |
| `clone(source, destination_folder_id, *, password=None)` | Server-side cloud copy from a share URL/code or UUID without consuming workstation bandwidth. |
| `create_direct_link(content_id, options=None)` / `update_direct_link(content_id, link_id, options)` / `delete_direct_link(content_id, link_id)` | Manage Premium direct links; the `auth` field is filtered from results. |
| `reset_token()` | Revoke the current owner token immediately (`POST /accounts/{accountId}/resettoken`); the response issues no replacement token, so the current session must sign in again. |
| `manage(action, target=None, *, destination=None, value=None, attribute=None, link_id=None, query=None, recursive=False, password=None, created_after=None, created_before=None, delete_after_expiry=None)` | Run a named management action: `account`, `servers`, `register`, `mkdir`, `rename`, `set`, `copy`, `move`, `import`, `search`, `direct-link`, `update-link`, `delete-link`, `restore`, `empty-recycle`, `reset-token`. `servers` and `register` need no owner token; the remaining owner-scoped actions do. `register` emails a sign-in link and never auto-replays. `delete_after_expiry` is valid only for the `set` action on `expiry`. |

### 4.7. Transport primitives

| Method | Description |
|---|---|
| `request(method, path, *, end=None, auth=True, website=False, **kw)` | Send one API request. Retries only for GET (or guest creation with `retry_guest`); adds `Authorization: Bearer`, plus `X-Website-Token` and `X-BL` when `website=True` and `auth_mode != "api"`; never follows redirects. |
| `session()` | Return the lease around the client's shared session. |
| `close()` | Close pooled sockets and temporary state. |
| `new_account(*, end=None)` | Create a guest account and store its token and root folder. |
| `require_owner()` | Raise `AUTH_REQUIRED` when the client has no owner token. |
| `rotate_token()` | Advance to the next pool token when rate-limited. |
| `pause(attempt, end, retry_after=None)` | Wait with exponential backoff and jitter, honouring `Retry-After` and the deadline. |
| `remaining(end)` | Return the timeout for the next request, or raise when cancelled or out of deadline. |
| `start_transfer()` | Reset the current AIMD window so the next transfer creates a fresh one with its own bounds; every top-level transfer command calls this before running. |
| `transfer_window(concurrency)` | Return the AIMD window throttling the transfer when `adaptive_rate=True`, or `None` when off. The window is created on the first call after each `start_transfer()` with bounds `max(1, min(concurrency, 1024))`; later calls in the same transfer return that same window. |

## 5. Result shapes

| Method | Primary keys in the result |
|---|---|
| `quota()` | `account_id`, `tier`, `root_folder`, `storage_bytes`, `file_count`, `folder_count`, `ip_traffic_today_bytes`, `ip_traffic_30d_bytes`, `free_tier_reference_cap_bytes`, `free_tier_reference_used_pct`, `active_days` |
| `upload()` | `ok`, `file_id`, `name`, `size`, `md5`, `sha256`, `verified_remote`, `page`, `public` (`null` when not requested), `public_requested`, and `link` when the service returns a usable identifier. If the publish request fails, `ok` is `false` and `error` holds the error (the file was still uploaded) |
| `download()` | Success: `file`, `path`, `size`, `ok: true`, `md5_ok` (`true` or `null`), `warnings`, plus `segments` for segmented downloads or `skipped: true` when the destination exists and matches. `dry_run`: adds `planned: true`. Failure: `file`, `ok: false`, `error` (as `as_dict()`) |
| `stream_download()` | `ok`, `file`, `size`, `md5`, `sha256`, `verified`, `warnings` |
| `dedup()` | `folder_id`, `recursive`, `same_name_only`, `keep`, `applied`, `scanned_files`, `duplicate_groups`, `duplicate_files`, `reclaimable_bytes`, `deleted_files`, `groups` |
| `clone()` | `ok`, `source`, `resolved_id`, `source_type`, `source_name`, `destination_folder_id`, `response` |
| `pack_upload()` | `ok`, `pack_version`, `pack_folder_id`, `chunk_size`, `part_count`, `parity_shards`, `resumed_parts`, `signed`, `manifest_file_id`, `original_name`, `total_size`, `sha256`, `merkle_sha256`, `code`, `link`, `warnings`, `compression` (`enabled`, `parts_compressed`, `parts_total`, `wire_bytes`, `plain_bytes`) |
| `pack_inspect()` | `ok`, `pack_version`, `original_name`, `total_size`, `sha256`, `merkle_sha256`, `part_count`, `parity_shards`, `parity_present`, `intact_shards`, `missing_parts`, `missing_parity`, `healable`, `signed`, `signature_verified`; plus `compression` and `parts` when the manifest records per-part codecs |
| `lifecycle_audit()` | `ok`, `folder_id`, `healthy`, `scanned_items`, `expiring_soon`, `frozen_files`, `missing_from_remote` |
| `lifecycle_keepalive()` | `ok`, `folder_id`, `new_expiry`, `updated_count`, `updated_ids` |
| `lifecycle_heal()` | `ok`, `folder_id`, `healed_files`, `created_folders`, `intact_skipped`, `files` |
| `watch()` | `ok`, `source`, `folder_id`, `cycles`, `sync_runs`, `total_uploaded`, `errors`, `last_error` |
| `reconcile_job()` | `reconciled`, `applied`, `actions` (each item has `kind` of `upload` or `mkdir`, `path`, `resolution`, `id`), plus `backup` when `apply=True` backed up the journal, or `reason` when there are no `inflight` records |

All other methods return Gofile's decoded JSON payload verbatim (for example `info` keeps `{status, data, metadata}`) or a summary dict from the corresponding engine.

## 6. `AsyncGofile` (HTTP/2)

```python
import asyncio
from gofile_tool import AsyncGofile


async def run() -> None:
    async with AsyncGofile(token="tok1", auth_mode="quickjs", http2=True) as client:
        info = await client.info("CONTENT_ID")
        print(info["data"]["name"])
        print(client.http2_enabled)


asyncio.run(run())
```

- **Construction**: `AsyncGofile(*, token=None, timeout=30.0, deadline=600.0, retries=3, auth_mode="auto", http2=True, **client_kwargs)`. Every `client_kwargs` is forwarded to the underlying `Gofile`.
- **Lifetime**: `async with` builds `httpx.AsyncClient(base_url=API, http2=True, timeout=timeout)` when `httpx` is installed, `http2=True`, and no `proxy`, `proxy_prefix`, or private CA bundle is set (it falls back to HTTP/1.1 if HTTP/2 setup fails). With custom transport settings the API uses `Gofile.request` in a thread to preserve proxy/TLS behaviour; `http2_enabled` is then `False`. `aclose()` closes both the async and the sync pools.
- **Attributes**: `sync_client` (the sync client performing all transfers), `token`, `http2_enabled`.
- **`request(method, path, *, website=False, params=None, json_body=None, auth=True)`**: uses the HTTP/2 path while the pool is active and `website=False`; otherwise runs `Gofile.request` in `asyncio.to_thread`. Only GETs retry (same `retries` budget, backoff, and deadline); mutations are never sent twice. `auth=False` is only for public endpoints that need no token, such as `POST /accounts`. `httpx.HTTPError` maps to `NETWORK_ERROR` (`retryable=True`).
- **Account & read methods**: when HTTP/2 is available, `account()` takes the async path for `GET /accounts/getid` + `GET /accounts/{id}`, returning full metadata with tokens filtered; otherwise it runs the sync transport in a thread. `new_account()` creates a guest in a thread; `create_account(email)` sends an unauthenticated registration email and never replays; `servers()` uses HTTP/2 when available; `quota()`, `info(...)` (full `sort_field`, `sort_direction`, `content_filter`, `max_depth` like the sync SDK), and `walk(code, password=None)` run the sync engine in a thread.
- **Management**: `manage(...)` and the wrappers `rename`, `set_attribute`, `copy`, `move`, `import_content`, `search`, `create_direct_link`, `update_direct_link`, `delete_direct_link` and `reset_token` cover the entire sync SDK management surface via `asyncio.to_thread` so the event loop never blocks. Mutation APIs still face owner/Premium checks server-side; `set_attribute` supports `delete_after_expiry`.
- **Transfers**: `mkdir()` uses HTTP/2; `delete()` uses HTTP/2 and accepts the API's successful `data: {}` response; `download`, `upload`, `pack_upload`, `pack_download`, `sync_push`, `sync_pull`, `deduplicate` keep running the sync engine in a thread.
- **Differences to remember**: `AsyncGofile.delete()` takes a `Sequence[str]`, while `Gofile.delete(*ids)` takes positional arguments. `AsyncGofile` has no sync `close()`; use `aclose()`.

## 7. `TokenPool`

```python
from gofile_tool import TokenPool

pool = TokenPool(["tok_primary", "tok_secondary"])
assert pool.current() == "tok_primary"
assert pool.rotate("tok_primary") == "tok_secondary"
assert pool.rotate() == "tok_primary"
```

`TokenPool` is a thread-safe round-robin pool of Gofile account tokens. The client calls `rotate()` itself when a token is rate-limited; `gft quota --token-pool` aggregates storage and traffic across every account in the pool. The CLI pool file (`--token-pool FILE`) must be a regular `0600` file, at most `1 MiB` and `10,000` tokens.

## 8. `GofileError`, error codes, and cooperative cancellation

```python
from gofile_tool import GofileError, i18n

i18n.set_language("vi")
error = GofileError("NOT_FOUND", "Content not found", http_status=404, api_status="error-notFound")
print(error.code, error.retryable, error.http_status, error.api_status, error.exit_code)
print(error.as_dict())
print(str(error))  # always stable English
```

- `GofileError(code, message, *, retryable=False, http_status=None, api_status=None)` provides `code`, `retryable`, `http_status`, `api_status`, the `exit_code` property, and `as_dict()`.
- `str(error)` is always English; `error.as_dict()["message"]` returns the translation for the active language. The SDK defaults to English: call `gofile_tool.i18n.set_language("vi")` for Vietnamese (the CLI applies `--lang` / `GFT_LANG` before parsing arguments; the environment variable alone does not change SDK language). The catalogue holds `226` messages plus two rewrite rules for composed messages; custom messages outside the catalogue pass through unchanged. `error.code` is never translated.
- `exit_code` mapping is stable: `2` (`INVALID_INPUT`, `UNSAFE_PATH`, `COLLISION`), `3` (`AUTH_REQUIRED`, `ACCESS_DENIED`, `NOT_FOUND`, `PREMIUM_REQUIRED`, `PASSWORD_REQUIRED`, `CONTENT_EXPIRED`, `CONTENT_FROZEN`), `4` (`NETWORK_ERROR`, `RATE_LIMIT`, `DEADLINE`, `BUSY`), `5` (`PARTIAL_FAILURE`, `INTEGRITY_ERROR`), `130` (`CANCELLED`), and `6` for everything else. Full catalogue: [Automation Contract](../reference/automation-contract.md).
- `gofile_tool.errors.error_summary(exc, limit=200)` builds a durable summary: only the exception type, the `GofileError` code, and text with every URL reduced to `scheme://host/…`, so capability links and query strings never reach journals, queues, or schedulers.
- Pass `cancel_event=threading.Event()` to `Gofile(...)` to cancel cooperatively across read/write chunks, the rate limiter, and retries; a cancelled operation raises `CANCELLED` (exit `130`).

## 9. Stream encryption: `transfers.crypto` and `transfers.envelope`

Both encryption modules are low-level APIs independent of the client; they need no token and no network.

```python
from gofile_tool.transfers.crypto import decrypt_file, encrypt_file

enc_meta = encrypt_file("plain.tar.gz", "plain.tar.gz.gftenc", "secret", kdf="argon2id")
dec_meta = decrypt_file("plain.tar.gz.gftenc", "restored.tar.gz", "secret")
```

| Module | Format | Public API |
|---|---|---|
| `gofile_tool.transfers.crypto` | `GFTENC01` (PBKDF2-HMAC-SHA256 `200,000` rounds + AES-256-GCM, `1 MiB` frames) and `GFTENC02` (adds Argon2id `64 MiB`, X25519 via HKDF-SHA256, `69`-byte header) | `encrypt_file`, `decrypt_file`, `encrypt_stream`, `decrypt_stream`, `decrypt_range`, `read_header`, `encrypted_geometry`, `encrypt_filename`, `decrypt_filename`, `generate_x25519_keypair` |
| `gofile_tool.transfers.envelope` | `GFTENC03`: one random 256-bit data key wrapped separately for each passphrase and each X25519 recipient; header up to `1 MiB`, `1 MiB` frames | `encrypt_file`, `decrypt_file`, `encrypt_stream`, `decrypt_stream`, `inspect_envelope`, `read_header`, `build_header` |

- `encrypt_file(source, dest, passphrase=None, *, kdf="pbkdf2", recipient_pubkey=None)` and `decrypt_file(source, dest, passphrase=None, *, private_key=None)` write atomically and reject an existing destination with `COLLISION`.
- In `transfers.envelope`, `encrypt_file(source, destination, *, passphrases=(), recipient_pubkeys=(), kdf="argon2id")` takes **multiple** passphrases and recipients; `decrypt_file(source, destination, *, passphrase=None, private_key=None)` needs only one of them.
- `decrypt_range` does O(1) random decryption by byte range on a local file or over HTTP `Range`; `encrypted_geometry` returns the frame geometry of an encrypted file. `read_header` reads the header and derives the key once; pass its result via `header=` so later `decrypt_range` calls reuse that key instead of re-deriving (200,000 PBKDF2 rounds or one Argon2id pass) per range.
- `encrypt_filename` / `decrypt_filename` deterministically encrypt file names with AES-256-GCM-SIV under a `gftn_` prefix.
- Wrong key, modified data, or a truncated stream all raise `INTEGRITY_ERROR` at the first frame with a broken GCM tag; no corrupt data is ever emitted.

## 10. Type checking, examples, and related documents

- The release ships `py.typed`; `mypy --strict src/gofile_tool` is clean across all `244` runtime modules.
- Examples under strict type checking: `examples/python_client.py`, `examples/sdk_v2_workflows.py`, `examples/cli_download.py`.
- Related documents: [Automation Contract](../reference/automation-contract.md) · [CLI reference](../reference/cli.md) · [Runtime limits](../reference/limits.md) · [MCP guide](mcp.md) · [Troubleshooting](troubleshooting.md).
