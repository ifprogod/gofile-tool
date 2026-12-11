# gofile-tool v0.2.3 — Limits, Exit Codes & API Contracts

## 1. Operational Ceilings (`0.2.3 beta thử nghiệm` vs `0.2.3`)

| Boundary | `0.2.3` | `0.2.3 beta thử nghiệm` | Flag / Module |
|---|---:|---:|---|
| SDK execution models | Sync `requests` HTTP/1.1 | **`Gofile` + `AsyncGofile` (`httpx[http2]`)** | `async_client.py` |
| Congestion control & credentials | Fixed rate + token file | **AIMD (`--adaptive-rate`) + OS `--token-keyring`** | `transfers/aimd.py`, `keyring_store.py` |
| Resumable segmented download | Restart `.part` on error | **Chunk-bitmap `.part.gftseg` (`--resume-segments`)** | `transfers/download_worker.py` |
| `pack-download` staging disk | `2x` temporary `.part` staging | **`0 bytes` parallel `os.pwrite` (`--direct-unpack`)** | `transfers/pack.py` |
| `pack-upload` fault tolerance | Exact all-parts required | **GF(2^8) Reed-Solomon (`--parity-shards 0..64`) + Merkle** | `transfers/erasure.py`, `pack.py` |
| Encryption envelope | `GFTENC01` PBKDF2 stream | **`GFTENC02` (`argon2id`, `X25519`, `AES-SIV`, `O(1)` seek)** | `transfers/crypto.py` |
| Manifest authenticity | Unsigned JSON | **Ed25519 canonical signing (`sign` / `verify-sig`)** | `transfers/signing.py` |
| Archive selective extraction | Full `.tar.gz` stream | **Seekable multi-frame `.tar.zst` + `.gftidx` (`archive-extract`)** | `transfers/archive.py` |
| Deduplicated backup snapshots | File-level sync only | **FastCDC Gear rolling-hash snapshots (`gft repo`)** | `transfers/repo.py` |
| Sync & remote walk speed | Single-thread DFS + full re-hash | **16-worker concurrent BFS + SQLite `(inode, mtime_ns)` cache** | `api/dedup.py`, `hash_cache.py` |
| Local protocol gateways | None | **HTTP `206` Range + WebDAV + S3 (`gft serve`)** | `gateways/{http_stream,webdav,s3}.py` |
| Git LFS & daemon ops | None | **`git-lfs` agent, `watch`, `lifecycle`, signed webhooks, `tui`** | `integrations/git_lfs.py`, `jobs/*` |
| MCP server transport & resources | `stdio`, `8` tools | **`stdio` + `streamable-http`, `10` tools + `gofile://` resources** | `gft-mcp --transport` |
| Workers / Segments / Journals | `1024` / `128` / `10M` SQLite | **`1024` / `128` / `10M` SQLite preserved** | Zero core dependency bloat (`4` deps) |

## 2. Deterministic Exit Codes

- `0`: Success (`ok: true`)
- `2`: `INVALID_INPUT` / `UNSAFE_PATH` / `COLLISION`
- `3`: `AUTH_REQUIRED` / `ACCESS_DENIED` / `PREMIUM_REQUIRED` / `WEBSITE_TOKEN_UNAVAILABLE`
- `4`: `NETWORK_ERROR` / `RATE_LIMIT` / `DEADLINE` / `BUSY`
- `5`: `PARTIAL_FAILURE` / `INTEGRITY_ERROR` / `BUDGET_EXCEEDED` / `INSUFFICIENT_SPACE`
- `6`: `FILESYSTEM_ERROR` / `SCHEMA_ERROR` / `WORKER_ERROR` / `INTERNAL_ERROR`
- `130`: `CANCELLED` (`SIGINT` / `SIGTERM`)
