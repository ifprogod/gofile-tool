# Runtime limits reference (`0.2.4` baseline + audit worktree)

Every numeric cap, range bound, and buffer size that `gofile-tool` enforces at runtime, with the
module that defines it. The values are compiled-in defaults from `src/gofile_tool`; they are not
configuration. Where a CLI flag or an MCP launcher option overrides a default, the option is named
in the **Effect** column.

> **Historical evidence note:** the API-reference snapshot used for `maxdepth=1..16` reports page age `2026-12-14`, after the original audit cutoff `2026-12-04`. The local client cap is 16; the upstream cap is not independently verified here. Performance claims dated `2026-12-13` are historical repository claims, not independently repeated measurements in the original audit. This documentation review (`2026-12-19`) was offline and did not validate current upstream behavior.

`tests/contract/docs/test_limits_reference.py` reads this page and compares every value with the
constant in the source tree, so the table cannot drift from the code: a renamed or changed constant
fails the contract suite.

## 1. API listing and pagination

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `MAX_DEPTH` | 1,024 | `api/contents/options.py` | Folder nesting depth accepted by `walk`; a deeper tree raises `SCHEMA_ERROR`. |
| `MAX_LISTING_DEPTH` | 16 | `api/contents/options.py` | Local `info --max-depth` validation cap (`1..16`), matching the retrieved API snapshot; the upstream cap is not independently verified here. Local traversal has separate `MAX_DEPTH=1,024`. |
| `MAX_PAGES` | 1,000,000 | `api/contents/options.py` | Pages read per folder by `walk`; reaching it raises `SCHEMA_ERROR`. |
| `MAX_DEDUP_PAGES` | 1,000,000 | `api/dedup.py` | Pages read per folder by `dedup` before it stops. |
| `MAX_RECONCILE_PAGES` | 1,000,000 | `jobs/reconcile.py` | Pages read per folder by `job-reconcile` before it stops. |
| `MAX_SYNC_PAGES` | 1,000,000 | `transfers/sync/tree.py` | Pages read per folder by `sync` before it stops. |

The page ceilings stop a listing that never ends. They do not bound memory: the records of a
listing that large are still collected.

## 2. Authentication

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `MAX_SCRIPT_BYTES` | 8 MiB | `authentication/quickjs_provider.py` | Download ceiling for the `wt.obf.js` website-token script. |
| `QUICKJS_MEMORY_LIMIT` | 64 MiB | `authentication/quickjs_provider.py` | Memory ceiling of the QuickJS context. |
| `MAX_POOL_BYTES` | 1 MiB | `authentication/token_pool.py` | Size ceiling of the `--token-pool` file. |
| `MAX_POOL_TOKENS` | 10,000 | `authentication/token_pool.py` | Tokens accepted in one pool. |

## 3. CLI, configuration, and errors

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `MAX_BATCH_TARGETS` | 1,000,000 | `cli/extended_commands/schema.py` | Targets accepted by one `gft batch` invocation. |
| `MAX_DISPLAY_FILES` | 50 | `cli/output.py` | Default rows of a Rich table (`--rows`); `--json` output is never truncated. |
| `MAX_CONFIG` | 16 MiB | `cli/profiles/model.py` | Size ceiling of the profiles configuration file. |
| `MAX_ENTRIES` | 200,000 | `cli/local_state.py` | Directory entries `gft state` walks per root before it reports the walk as truncated. |
| `_SUMMARY_LIMIT` | 200 | `errors.py` | Default character limit of `error_summary`. |

## 4. Control plane and filesystem

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `_TAIL_WINDOW` | 64 KiB | `controlplane/audit.py` | Bytes read from the end of the audit log to find its last hash. |
| `_LOCK_TIMEOUT` | 5.0 s | `controlplane/audit.py` | How long an audit append waits for the log lock before it fails with `BUSY`. |
| `PARALLEL_HASH_MIN_BYTES` | 8 MiB | `filesystem/source.py` | Files of this size or larger are hashed by two threads (SHA-256 and MD5). |
| `_HASH_CHUNK_BYTES` | 1 MiB | `filesystem/source.py` | Read size of one hashing chunk. |

## 5. Local gateways (`gft serve`)

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `SPOOL_CHUNK_BYTES` | 1 MiB | `gateways/http_errors.py` | Chunk size used to spool request bodies to disk. |
| `STREAM_WINDOW_BYTES` | 4 MiB | `gateways/http_ranges.py` | Window size of a relayed `GET` body. |
| `MAX_S3_OBJECT_BYTES` | 512 MiB | `gateways/s3/write.py` | Largest object the S3 gateway accepts; a larger `Content-Length` gets `413 EntityTooLarge`. |
| `MAX_WEBDAV_PUT_BYTES` | 512 MiB | `gateways/webdav.py` | Largest `PUT` body the WebDAV gateway accepts; a larger one gets `413`. |
| `MAX_XML_BYTES` | 1 MiB | `gateways/xml_codec.py` | Largest XML body parsed for WebDAV and S3 requests. |

## 6. Archive extraction

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `DEFAULT_MAX_EXTRACTED_BYTES` | 64 GiB | `extraction_hardening.py` | Default byte budget of `ExtractionBudget`. |
| `DEFAULT_MAX_EXTRACTED_FILES` | 1,000,000 | `extraction_hardening.py` | Default file budget of `ExtractionBudget`. |
| `DEFAULT_MAX_MEMBERS` | 100,000 | `transfers/archive/tar_safety.py` | Default member ceiling of `SafeTarExtractor.extract_all`. |
| `DEFAULT_MAX_TOTAL_BYTES` | 64 GiB | `transfers/archive/tar_safety.py` | Default total byte ceiling of `SafeTarExtractor.extract_all`. |
| `DEFAULT_MAX_MEMBER_BYTES` | 16 GiB | `transfers/archive/tar_safety.py` | Default per-member byte ceiling of `SafeTarExtractor.extract_all`. |

`DEFAULT_MAX_TOTAL_BYTES` is the same constant as `DEFAULT_MAX_EXTRACTED_BYTES` of
`extraction_hardening.py`: both extractors share one default budget.

## 7. Git LFS

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `_LFS_PAGE_SIZE` | 1,000 | `integrations/git_lfs.py` | Listing page size used by `gft git-lfs`. |
| `_LFS_MAX_PAGES` | 10,000 | `integrations/git_lfs.py` | Pages read per folder, which is ten million objects. |

## 8. MCP server (`gft-mcp`)

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `MAX_RESULT_BYTES` | 128 KiB | `integrations/mcp/execution.py` | Default ceiling of one serialized tool result; a larger result fails with `RESULT_TOO_LARGE`. |
| `MIN_RESULT_BYTES` | 1,024 | `integrations/mcp/launcher_policy.py` | Smallest accepted `--max-result-bytes`. |
| `MAX_SUMMARY_JOBS` | 1,000,000 | `integrations/mcp/policy.py` | Jobs scanned by one queue summary. |
| `MAX_SCAN_ENTRIES` | 10,000,000 | `integrations/mcp/server/limits.py` | Entries scanned by `gofile_plan_upload`. |
| `MAX_SCAN_DEPTH` | 1,024 | `integrations/mcp/server/limits.py` | Depth scanned by `gofile_plan_upload`. |
| `MAX_FILE_BYTES` | 64 MiB | `integrations/mcp/server/limits.py` | Default per-file ceiling for MCP downloads and uploads; `--max-file-bytes 0` removes it. |
| `MAX_RESOURCE_PREVIEW_BYTES` | 64 KiB | `integrations/mcp/server/limits.py` | Largest file returned inline by the `gofile://content/{code}` resource. |
| `METADATA_PAGE_SIZE` | 100 | `integrations/mcp/server/limits.py` | Default page size of the remote metadata tools. |
| `REQUEST_TIMEOUT` | 10.0 s | `integrations/mcp/server/limits.py` | Default timeout of one API request. |
| `OPERATION_DEADLINE` | 60.0 s | `integrations/mcp/server/limits.py` | Default deadline of one tool operation. |
| `DOWNLOAD_RATE` | 2 MiB/s | `integrations/mcp/server/limits.py` | Default pacing rate of MCP downloads. |
| `DOWNLOAD_WORKERS` | 2 | `integrations/mcp/server/limits.py` | Default parallel file workers of MCP downloads. |

## 9. Jobs: download queue, disposable downloads, journal, webhooks

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `MAX_QUEUE_JOBS` | 1,000,000 | `jobs/download_queue/model.py` | Jobs stored by the persistent download queue. |
| `MAX_QUEUE_WORKERS` | 1,024 | `jobs/download_queue/model.py` | Parallel file workers of one queued job. |
| `MAX_DRAIN_JOBS` | 128 | `jobs/download_queue/model.py` | Jobs run in parallel by `gft queue drain --jobs`. |
| `MAX_JOURNAL` | 512 MiB | `jobs/journal/json.py` | Size ceiling of one JSON journal snapshot. |
| `MAX_JOBS` | 256 | `jobs/temp_downloads/common.py` | Simultaneous links of a disposable download run (`-j/--jobs`). |
| `MAX_WORKERS` | 1,024 | `jobs/temp_downloads/common.py` | Parallel files per link (`-w/--workers`). |
| `MAX_COMBINED_WORKERS` | 4,096 | `jobs/temp_downloads/common.py` | Ceiling of `jobs × workers` in one run. |
| `MAX_RETRY_DELAY` | 30.0 s | `jobs/webhooks.py` | Longest delay between two webhook retries. |

## 10. Transfers: download, sync, upload

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `MAX_DOWNLOAD_WORKERS` | 1,024 | `transfers/download.py` | `-w/--workers` range of `download`. |
| `MAX_SEGMENTS` | 128 | `transfers/download_worker/common.py` | `--segments` range per file. |
| `MIN_SEGMENT_SIZE` | 1 MiB | `transfers/download_worker/segmented.py` | Smallest segment; a file is split only when it is at least twice this size. |
| `MAX_SYNC_PUSH_WORKERS` | 256 | `transfers/sync/common.py` | Workers of the push phase of `sync`. |
| `MAX_SYNC_PULL_WORKERS` | 1,024 | `transfers/sync/pull.py` | Workers of the pull phase of `sync`. |
| `_DUPLICATE_WARNING_LIMIT` | 20 | `transfers/sync/tree.py` | Duplicate-destination warnings printed per run. |
| `DEFAULT_MAX_PLAN_FILES` | 10,000,000 | `transfers/upload_plan.py` | Default file ceiling of `plan_upload` (`--max-files`). |
| `DEFAULT_MAX_PLAN_ENTRIES` | 10,000,000 | `transfers/upload_plan.py` | Default entry ceiling of `plan_upload`. |
| `MAX_KEY_BYTES` | 4,096 | `transfers/plan_token.py` | Byte ceiling of the signing-key file of `upload --sign-plan`; a different size is refused as `INVALID_INPUT`. |
| `MAX_TOKEN_BYTES` | 8,192 | `transfers/plan_token.py` | Byte ceiling of an `--plan-token`; longer input is refused before parsing. |
| `MAX_INTENT_BYTES` | 8 MiB | `transfers/intent.py` | Size ceiling of one `--idempotency-key` intent file (including the replayed result); a larger result fails instead of being stored. |
| `DEFAULT_MAX_BLOB_CACHE_BYTES` | 5 GiB | `cache/store.py` | Default LRU quota for `download --use-cache` blobs (`GFT_CACHE_MAX_BYTES`, `--cache-size`); eviction drops the least recently used first. |
| `DEFAULT_MAX_PLAN_DEPTH` | 1,024 | `transfers/upload_plan.py` | Default depth ceiling of `plan_upload`. |
| `MAX_UPLOAD_WORKERS` | 256 | `transfers/upload_tree/job.py` | `--upload-workers` range of `upload --recursive`. |
| `MAX_DURABLE_FILES` | 10,000,000 | `transfers/upload_tree/prepare.py` | Files accepted by one durable `upload --recursive` job. |
| `JSON_CHECKPOINT_INTERVAL` | 0.2 s | `transfers/upload_tree/ledger.py` | Shortest interval between two JSON journal checkpoints. |

## 11. Pack, repository, erasure coding, and encryption

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `MIN_CHUNK_BYTES` | 1 MiB | `transfers/pack/limits.py` | Smallest `--chunk-size` of `pack-upload`. |
| `DEFAULT_CHUNK_BYTES` | 64 MiB | `transfers/pack/limits.py` | Default `--chunk-size` of `pack-upload`. |
| `MAX_PACK_WORKERS` | 256 | `transfers/pack/limits.py` | `-w/--workers` range of `pack-upload`. |
| `MAX_DATA_SHARDS` | 128 | `transfers/erasure.py` | Data shards per Reed–Solomon stripe. |
| `MAX_PARITY_SHARDS` | 64 | `transfers/erasure.py` | `--parity-shards` range (`0..64`). |
| `MAX_PARITY_HEAL_BYTES` | 4 GiB | `transfers/pack/heal.py` | In-memory Reed–Solomon stripe ceiling for `pack-heal --source parity`; larger packs need `--source-file`. |
| `MAX_TOTAL_SHARDS` | 255 | `transfers/erasure.py` | Ceiling of `data + parity` shards: GF(2^8) has 255 non-zero elements, so a stripe cannot be wider. |
| `DEFAULT_MIN_CHUNK` | 64 KiB | `transfers/repo/common.py` | FastCDC minimum chunk size. |
| `DEFAULT_AVG_CHUNK` | 256 KiB | `transfers/repo/common.py` | FastCDC average chunk size. |
| `DEFAULT_MAX_CHUNK` | 1 MiB | `transfers/repo/common.py` | FastCDC maximum chunk size. |
| `MAX_REPO_WORKERS` | 128 | `transfers/repo/common.py` | `-w/--workers` range of `repo backup` and `repo restore`. |
| `FRAME_PLAIN_BYTES` | 1 MiB | `transfers/crypto/common.py` | Plaintext frame size of the `GFTENC02` stream format. |
| `FRAME_BYTES` | 1 MiB | `transfers/envelope/common.py` | Frame size of the `GFTENC03` envelope format. |
| `MAX_HEADER_BYTES` | 1 MiB | `transfers/envelope/stream.py` | Largest accepted `GFTENC03` envelope header. |

`pack-upload` raises `--chunk-size` on its own when parity is requested and the file would need
more than `MAX_DATA_SHARDS` data shards, so `--parity-shards` never implies a wider stripe than
`MAX_TOTAL_SHARDS`.

## 12. Web console

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `MIN_TOKEN_LENGTH` | 32 | `webui/__init__.py` | Shortest accepted access token of the web console. |
| `MIN_TOKEN_DISTINCT` | 12 | `webui/__init__.py` | Fewest distinct characters an access token must contain. |

## 13. Sizing

The caps are upper bounds, not throughput targets. Measure on the target machine before raising
worker counts. The following **single-run synthetic loopback** measurements were captured during
the `2026-12-04` audit on Linux x86_64, Python `3.13.18`, 2 vCPU and about 1.9 GiB RAM. They verify
client behavior and hashes, not Gofile/CDN or Internet performance; they are not medians or a stable
capacity guarantee.

| Payload | Segments | Transfer time | Throughput | Peak client RSS |
|---|---:|---:|---:|---:|
| 1 GiB | 1 | 5.548 s | 184.58 MiB/s | 39,380 KiB |
| 1 GiB | 2 | 3.474 s | 294.74 MiB/s | 41,680 KiB |
| 1 GiB | 4 | 3.062 s | 334.43 MiB/s | 45,928 KiB |
| 1 GiB | 8 | 3.203 s | 319.65 MiB/s | 54,156 KiB |
| 4 GiB | 1 | 23.154 s | 176.90 MiB/s | 39,392 KiB |
| 4 GiB | 4 | 29.526 s | 138.73 MiB/s | 45,796 KiB |

These were not repeated: on 1 GiB, 4 segments were fastest in this run and 8 was slower; on 4 GiB,
1 segment beat 4. Treat `--segments` as a workload-dependent tuning parameter, not a universal
speedup. Every run verified provider MD5 and independent SHA-256 against the synthetic Range server.

The repository also contains older capacity claims (including 200,000-file planning and million-row
journal timings) without evidence re-run in this audit; their dates/details are not used as current
measurements here. The `10,000,000`-file ceilings are validation limits, not proof that a job of that
size fits in memory.

## 14. Not a cap

| Constant | Value | Defined in | Effect |
|---|---:|---|---|
| `FREE_TRAFFIC_REFERENCE_BYTES` | 100,000,000,000 | `api/quota.py` | Display reference for the observed free-tier traffic allowance (about 100 GB per 30 days). `quota` reports usage against it; nothing is enforced. |
