---
name: gofile-tool
description: >-
  Verified Gofile.io file, archive, FastCDC backup repository, and UNIX-pipe
  transfers, QuickJS website-token auth (~80 ms script evaluation, no browser),
  AsyncGofile HTTP/2 multiplexing, AIMD congestion pacing, OS keyring
  credentials, 128-segment resumable HTTP
  Range downloads, zero-staging Reed-Solomon pack-upload/unpack, indexed .tar
  single-member extraction, GFTENC02 Argon2id/X25519/AES-SIV/Ed25519 security,
  HTTP 206/WebDAV/S3 local gateways, Git LFS custom transfer agent, lifecycle and
  watch commands, dual-pane Rich dashboard (`gft tui`, `--once` or interactive prompt), and MCP v2 server using gofile-tool (gft)
  v0.2.8.
license: Apache-2.0
compatibility: >-
  Python >=3.11 for all features, including MCP. Core dependencies are requests, PySocks,
  requests-toolbelt, rich, and defusedxml. Optional `gofile-tool[quickjs]`,
  `gofile-tool[crypto]`, `gofile-tool[http2]`, `gofile-tool[zstd]`,
  `gofile-tool[keyring]`, `gofile-tool[browser]`, and `gofile-tool[mcp]`.
metadata:
  package: gofile-tool
  package_version: 0.2.8
  entrypoints: gft, gofile-tool, gf, gft-mcp, gft-check-downloads
---

# gofile-tool (v0.2.8) Official Agent Skill

Operate Gofile.io safely and at maximum hardware throughput via `gft` (`gofile-tool`), the `gofile_tool` Python SDK v3 (`Gofile` & `AsyncGofile`), local HTTP/WebDAV/S3 gateways, or `gft-mcp` v2.

See [references/limits-and-contracts.md](references/limits-and-contracts.md) for exact operational ceilings, exit codes, and the contracts an agent must not break.

## 1. Environment & Fast Preflight

1. Install with all optional acceleration extras (no 300 MB Chromium needed):
   ```bash
   python3 -m pip install 'gofile-tool[all]'
   ```
2. Run offline and QuickJS preflight diagnostics:
   ```bash
   gft doctor --local --json
   gft doctor --auth-mode quickjs --json
   ```
3. Discover commands offline before executing anything:
   ```bash
   gft commands --group transfer
   gft examples sync
   gft help stream-upload
   ```

New operators: the five-minute quickstart at
https://ifprogod.github.io/gofile-tool/guides/quickstart/ covers install, first upload,
and first download before anything below.

## 2. Hard Security & Credential Rules

- **Never pass tokens, passwords, or encryption/signing keys on argv.**
- Supply tokens via `--token-file ./account.token` (`0600`), `--token-pool ./pool.tokens`, `--token-keyring gofile-tool:default`, `GOFILE_TOKEN`, or `--token-stdin`.
- Supply secrets via `--password-env`, `--key-env`, `--identity-key-env`, `--sign-key-env`, `--gateway-auth-env`, and `--webhook-secret-env`.
- Guest uploads (`upload`, `archive-upload`, `stream-upload`) require `--export-token ./guest.token` (`--force` to overwrite).
- Prefer `--auth-mode quickjs` or `--auth-mode auto` in containers and CI/CD.
- Pass `--json` in automation (except `stream-download` to `stdout` and `git-lfs --lfs-mode transfer`).
- `--token-stdin` cannot be combined with `stream-upload`, `stream-download`, `serve`, `tui`, `git-lfs`, `batch -`, `guest`, `--token-file`, `--token-pool`, `--token-keyring`, or `GOFILE_TOKEN`; it needs piped or redirected stdin.

## 3. Core `0.2.8` CLI Workflows

### FastCDC Content-Defined Deduplicated Backup Repository (`repo`)
```bash
gft repo --repo-action init --folder-id FOLDER_UUID --token-file ./acc1.token --json
GFT_KEY="secret" gft repo ./workspace --repo-action backup --folder-id FOLDER_UUID --tag v1 --key-env GFT_KEY --token-file ./acc1.token --json
GFT_KEY="secret" gft repo --repo-action snapshots --folder-id FOLDER_UUID --key-env GFT_KEY --token-file ./acc1.token --json
GFT_KEY="secret" gft repo --repo-action restore --folder-id FOLDER_UUID --snapshot-id latest -o ./restored --key-env GFT_KEY --token-file ./acc1.token --json
GFT_KEY="secret" gft repo --repo-action check --folder-id FOLDER_UUID --prune --yes --key-env GFT_KEY --token-file ./acc1.token --json
```

Encrypted repositories require `--key-env` for every action, including `snapshots` and `check`; snapshot metadata is encrypted together with the chunks. `backup` rejects a passphrase for a plaintext repository (`INVALID_INPUT`).

### Reed-Solomon Erasure-Coded Pack & Zero-Staging Direct Unpack (`pack-upload` / `pack-download` / `pack-inspect`)
```bash
gft pack-upload ./huge.iso --chunk-size 64MiB --parity-shards 2 -w 16 --folder-id FOLDER_UUID --public --auth-mode quickjs --token-file ./acc1.token --json
gft pack-inspect CONTENT_ID --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored --direct-unpack -w 16 --auth-mode quickjs --token-file ./acc1.token --json
```

### Indexed Archives & `GFTENC02` / `GFTENC03` Public-Key / Argon2id Crypto
```bash
gft keygen --key-type x25519 -o ./recipient.key.json --json
gft keygen --key-type ed25519 -o ./signer.key.json --json
gft archive-upload ./project --folder-id FOLDER_UUID --archive-compression none --public --auth-mode quickjs --token-file ./acc1.token --json
gft archive-extract CONTENT_ID --member src/main.py -o ./single --auth-mode quickjs --json
GFT_KEY="secret" gft encrypt ./report.pdf -o ./report.pdf.gftenc --key-env GFT_KEY --json
GFT_KEY="secret" gft envelope-encrypt ./report.pdf -o ./report.pdf.gftenc03 --key-env GFT_KEY --recipient 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef --json
```

`gft keygen` writes `{algorithm, public_key, private_key}` (hex); pass the 64-hex `public_key` to `--recipient-pubkey` (`GFTENC02`) or `--recipient` (`GFTENC03`, repeatable), and keep `private_key` in an environment variable for `--identity-key-env`. `gft encrypt` needs at least one of `--key-env` / `--recipient-pubkey`.

`archive-extract` needs the `.gftidx.json` index, which the CLI `archive-upload` publishes only with `--archive-compression none` and without `--key-env` / `--recipient-pubkey`. The SDK `archive_upload(..., compression="zst", with_index=True)` publishes a seekable multi-frame `.tar.zst` plus index (`gofile-tool[zstd]`). `encrypt`, `decrypt`, `envelope-encrypt`, `envelope-decrypt`, and `archive-extract` never overwrite an existing output (`COLLISION`); `archive-download` overwrites extracted files only with `--overwrite`.

### Local Protocol Gateways (`serve`: HTTP 206 Range / WebDAV / S3), Git LFS, Watch & Lifecycle
```bash
gft serve CONTENT_ID --protocol http --bind-host 127.0.0.1 --port 8080 --auth-mode quickjs
gft serve FOLDER_UUID --protocol webdav --port 8081 --token-file ./acc1.token
gft serve FOLDER_UUID --protocol s3 --bucket artifacts --port 9000 --token-file ./acc1.token
gft serve FOLDER_UUID --protocol webdav --mount /mnt/gofile --token-file ./acc1.token --rclone-arg=--vfs-cache-mode=full --dry-run
gft git-lfs FOLDER_UUID --lfs-mode config --json
gft watch ./dataset --folder-id FOLDER_UUID --hash-cache ./.gft-hashes.sqlite --max-cycles 1 --token-file ./acc1.token --json
gft lifecycle FOLDER_UUID --lifecycle-action audit --warn-days 7 --token-file ./acc1.token --json
gft tui --once --token-file ./acc1.token
```

`--mount DIR` starts that WebDAV gateway and hands the tree to `rclone mount :webdav:` in the foreground; it requires `--protocol webdav`, an absolute existing real directory, and `rclone` on `PATH` (`MOUNT_UNAVAILABLE` otherwise). `gft doctor --local` reports the `RCLONE` check without reading a credential. `--rclone-arg` is repeatable, and `--dry-run` returns the exact argv plus `rclone_path`, so a machine without rclone can still see the plan.

## 4. Bundled Helper Scripts

- `scripts/preflight_check.py`: Offline readiness + optional live QuickJS/quota check.
- `scripts/reconcile_inflight.py`: Safe JSON & SQLite-WAL `inflight` journal reconciliation.
- `scripts/cleanup_locks.py`: Cross-platform idle lockfile cleaner.

## 5. Python SDK v3 (`Gofile` + `AsyncGofile` HTTP/2)

```python
import asyncio
from gofile_tool import AsyncGofile, Gofile


async def run() -> None:
    async with AsyncGofile(token="tok1", auth_mode="quickjs", http2=True) as client:
        info = await client.info("CONTENT_ID")
        print(info["data"]["name"])


with Gofile(token_pool=["tok1", "tok2"], auth_mode="quickjs", adaptive_rate=True) as sync_client:
    sync_client.repo_init("FOLDER_UUID")
    sync_client.repo_backup("./src", "FOLDER_UUID", tag="nightly")
```

## 6. MCP Server (`gft-mcp`)

The operator fixes every capability at startup; tool arguments can never widen it. There are no delete or publish tools.

| Flag | Adds |
|---|---|
| `--read-root DIR` (required) | `gofile_plan_upload`, `gofile_job_status` (offline) |
| `--allow-network` + `GOFILE_TOKEN` | `gofile_info` |
| `+ --allow-tree` | `gofile_tree` |
| `+ --allow-account` | `gofile_quota`, `gofile_dedup` (read-only) |
| `+ --allow-pack` | `gofile_pack_inspect` |
| `+ --allow-repo` | `gofile_repo_snapshots` (`key_env` for an encrypted repository) |
| `+ --download-root DIR` | `gofile_download` |
| `+ --allow-upload --upload-folder-id UUID` | `gofile_upload` (`public=False`) |
| `+ --allow-resources` | `gofile://content/{code}` preview (`<= 64 KiB`) |

`--transport streamable-http` (default path `127.0.0.1:8000/mcp`) and the legacy `--transport sse` (default path `/sse`, `GET /sse` plus `POST /messages/` for older clients) bind the same explicit policy (`--host`, `--port`, `--path`; HTTP flags are rejected with `stdio`); a loopback bind validates `Host` and `Origin`. HTTP transports accept opt-in bearer auth (`--http-token-file` or `GFT_MCP_HTTP_TOKEN`): when a token is configured, requests without it are refused with `401`; the same transports can also report transfer progress (`--progress`). `--scope`, `--max-result-bytes`, `--max-concurrent`, `--max-file-bytes`, and `--operation-deadline` bound every call. A policy error prints `Invalid MCP policy: …` and exits `2`.

`tools/list` publishes the stable `GofileToolMCPResultV1` output schema for the existing `{"ok": true, "data": ...}` / `{"ok": false, "error": {"code", "message"}}` result envelope. The schema intentionally leaves `data` open; interpret it using each tool's documented fields. Read-only tools advertise `readOnlyHint=true`, `destructiveHint=false`, and `idempotentHint=true`; these are advisory client hints, not authorization. Upload and download are not marked idempotent, and the result envelope itself is unchanged.
