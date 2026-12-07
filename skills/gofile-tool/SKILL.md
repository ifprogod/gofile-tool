---
name: gofile-tool
description: >-
  Verified Gofile.io file, archive, FastCDC backup repository, and UNIX-pipe
  transfers, QuickJS ~80ms website-token auth, AsyncGofile HTTP/2 multiplexing,
  AIMD congestion pacing, OS keyring credentials, 128-segment resumable HTTP
  Range downloads, zero-staging Reed-Solomon pack-upload/unpack, seekable Zstd
  archive extraction, GFTENC02 Argon2id/X25519/AES-SIV/Ed25519 security, HTTP
  206/WebDAV/S3 local gateways, Git LFS custom transfer agent, lifecycle/watch
  daemons, dual-pane Rich TUI, and MCP v2 server using gofile-tool (gft) v0.3.3.
license: Apache-2.0
compatibility: >-
  Python >=3.9 (MCP requires >=3.10). Zero extra core deps beyond requests,
  PySocks, requests-toolbelt, and rich. Optional `gofile-tool[quickjs]`,
  `gofile-tool[crypto]`, `gofile-tool[http2]`, `gofile-tool[zstd]`,
  `gofile-tool[keyring]`, `gofile-tool[browser]`, and `gofile-tool[mcp]`.
metadata:
  package: gofile-tool
  package_version: 0.3.3
  entrypoints: gft, gofile-tool, gf, gft-mcp, gft-check-downloads
---

# gofile-tool (v0.3.3) Official Agent Skill

Operate Gofile.io safely and at maximum hardware throughput via `gft` (`gofile-tool`), the `gofile_tool` Python SDK v3 (`Gofile` & `AsyncGofile`), local HTTP/WebDAV/S3 gateways, or `gft-mcp` v2.

See [references/limits-and-contracts.md](references/limits-and-contracts.md) for exact operational ceilings and exit codes.

## 1. Environment & Fast Preflight

1. Install with all optional acceleration extras (no 300 MB Chromium needed):
   ```bash
   python3 -m pip install 'gofile-tool[all,mcp]'
   ```
2. Run offline and QuickJS preflight diagnostics:
   ```bash
   gft doctor --local --json
   gft doctor --auth-mode quickjs --json
   ```

## 2. Hard Security & Credential Rules

- **Never pass tokens, passwords, or encryption/signing keys on argv.**
- Supply tokens via `--token-file ./account.token` (`0600`), `--token-pool ./pool.tokens`, `--token-keyring default`, `GOFILE_TOKEN`, or `--token-stdin`.
- Supply secrets via `--password-env`, `--key-env`, `--identity-key-env`, `--sign-key-env`, `--gateway-auth-env`, and `--webhook-secret-env`.
- Guest uploads (`upload`, `archive-upload`, `stream-upload`) require `--export-token ./guest.token` (`--force` to overwrite).
- Prefer `--auth-mode quickjs` or `--auth-mode auto` in containers and CI/CD.
- Pass `--json` in automation (except `stream-download` to `stdout` and `git-lfs --lfs-mode transfer`).

## 3. Core `0.3.3` CLI Workflows

### FastCDC Content-Defined Deduplicated Backup Repository (`repo`)
```bash
gft repo --repo-action init --folder-id FOLDER_UUID --token-file ./acc1.token --json
GFT_KEY="secret" gft repo ./workspace --repo-action backup --folder-id FOLDER_UUID --tag v1 --key-env GFT_KEY --token-file ./acc1.token --json
GFT_KEY="secret" gft repo --repo-action snapshots --folder-id FOLDER_UUID --key-env GFT_KEY --token-file ./acc1.token --json
GFT_KEY="secret" gft repo --repo-action restore --folder-id FOLDER_UUID --snapshot-id latest -o ./restored --key-env GFT_KEY --token-file ./acc1.token --json
GFT_KEY="secret" gft repo --repo-action check --folder-id FOLDER_UUID --prune --yes --key-env GFT_KEY --token-file ./acc1.token --json
```

Encrypted repositories require `--key-env` for every action, including `snapshots` and `check`; snapshot metadata is encrypted together with the chunks.

### Reed-Solomon Erasure-Coded Pack & Zero-Staging Direct Unpack (`pack-upload` / `pack-download` / `pack-inspect`)
```bash
gft pack-upload ./huge.iso --chunk-size 64MiB --parity-shards 2 -w 16 --folder-id FOLDER_UUID --public --auth-mode quickjs --token-file ./acc1.token --json
gft pack-inspect CONTENT_ID --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored --direct-unpack -w 16 --auth-mode quickjs --token-file ./acc1.token --json
```

### Seekable Zstandard Archives & `GFTENC02` Public-Key / Argon2id Crypto
```bash
gft keygen --key-type x25519 -o ./recipient.key.json --json
gft keygen --key-type ed25519 -o ./signer.key.json --json
gft archive-upload ./project --folder-id FOLDER_UUID --archive-compression zstd --public --auth-mode quickjs --token-file ./acc1.token --json
gft archive-extract CONTENT_ID --member src/main.py -o ./single --auth-mode quickjs --json
```

### Local Protocol Gateways (`serve`: HTTP 206 Range / WebDAV / S3), Git LFS, Watch & Lifecycle
```bash
gft serve CONTENT_ID --protocol http --bind-host 127.0.0.1 --port 8080 --auth-mode quickjs
gft serve FOLDER_UUID --protocol webdav --port 8081 --token-file ./acc1.token
gft serve FOLDER_UUID --protocol s3 --bucket artifacts --port 9000 --token-file ./acc1.token
gft git-lfs FOLDER_UUID --lfs-mode config --json
gft watch ./dataset --folder-id FOLDER_UUID --hash-cache ./.gft-hashes.sqlite --max-cycles 1 --token-file ./acc1.token --json
gft lifecycle FOLDER_UUID --lifecycle-action audit --warn-days 7 --token-file ./acc1.token --json
gft tui --once --token-file ./acc1.token
```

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
