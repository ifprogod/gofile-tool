# CLI workflows, high-throughput transfers, sync, and presentation (`0.3.3`)

[Tiếng Việt, full operational recipes](cli-workflows.vi.md) ·
[CLI reference](../reference/cli.md) · [Generated option catalog](../reference/cli-options.md).
This guide covers version **`0.3.3`**.

## 1. Discover commands offline before executing

```bash
gft commands --group transfer
gft commands --group manage
gft commands --search archive --json
gft examples sync
gft help stream-upload
gft help skill
```

Discovery is 100% offline and never creates network clients, accounts, or credentials.

## 2. Fast ~80 ms QuickJS auth & Multi-Account TokenPool

```bash
gft guest --export-token ./acc1.token --json
gft quota --token-file ./acc1.token --auth-mode quickjs --json
gft quota --token-pool ./pool.tokens --auth-mode quickjs --json
```

- `--auth-mode quickjs` / `--auth-mode auto` runs `wt.obf.js` inside an embedded `64 MiB` QuickJS sandbox (~80 ms, zero browser dependencies).
- `--token-pool FILE` (`0600`) rotates across multiple Gofile tokens automatically on HTTP `429 RATE_LIMIT`.

## 3. Segmented downloads, UNIX pipes, encrypted archives, zero-disk pack, sync, dedup & clone

```bash
# 1024-worker / 128-segment parallel Range download:
gft dl CONTENT_ID -o ./downloads -w 32 --segments 16 --auth-mode quickjs --token-pool ./pool.tokens --json

# Zero-disk UNIX pipe streaming (stdin -> Gofile -> stdout) with SHA-256 + MD5 check:
tar -czf - ./logs | gft stream-upload --name logs.tar.gz --folder-id FOLDER_ID --upload-region fastest --token-file ./acc1.token --auth-mode quickjs --json
gft stream-download CONTENT_ID --token-file ./acc1.token --auth-mode quickjs > ./logs.tar.gz

# Directory .tar.gz + GFTENC01 AES-256-GCM encryption + SafeTarExtractor extraction:
GFT_KEY='passphrase' gft archive-upload ./src --folder-id FOLDER_ID --key-env GFT_KEY --token-file ./acc1.token --auth-mode quickjs --json
GFT_KEY='passphrase' gft archive-download CONTENT_ID -o ./restored --key-env GFT_KEY --token-file ./acc1.token --auth-mode quickjs --json

# Zero-temp-disk _SliceStream chunking & reassembly:
gft pack-upload ./vm.raw --chunk-size 64MiB -w 16 --folder-id FOLDER_ID --token-file ./acc1.token --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored_vm -w 16 --segments 8 --token-file ./acc1.token --auth-mode quickjs --json

# Incremental sync (push, --pull, --mirror --yes, --bidirectional), dedup & cloud clone:
gft sync ./dataset --folder-id FOLDER_ID -w 16 --bidirectional --auth-mode quickjs --token-file ./acc1.token --json
gft dedup FOLDER_ID --recursive --apply --yes --auth-mode quickjs --token-file ./acc1.token --json
gft clone SHARE_CODE --destination FOLDER_ID --auth-mode quickjs --token-file ./acc1.token --json
```

## 4. Ten-million-file SQLite WAL uploads, `gft queue`, and `gft check`

```bash
gft upload ./lake --recursive --folder-id FOLDER_ID --job-dir ./lake.job --journal-backend sqlite --upload-workers 32 --auth-mode quickjs --token-file ./acc1.token --json
gft job-reconcile --job-dir ./lake.job --apply --auth-mode quickjs --token-file ./acc1.token --json
gft queue add CONTENT_ID --queue-dir ./queue --out ./downloads --workers 16
gft queue drain --queue-dir ./queue --jobs 8 --token-file ./acc1.token --auth-mode quickjs
gft ck links.txt -x --token-file ./acc1.token --budget 20GiB -j 8 -w 16 --auth-mode quickjs
```

## 5. Terminal controls, Profiles (`16 MiB`), and Bundled Agent Skill (`gft skill`)

| Control | Contract (`0.3.3`) |
|---|---|
| `--theme cyan/violet/ocean/mono` | Fixed accent palette; `mono` disables color |
| `--width 40..1000` | Rich output width, default terminal auto-detection |
| `--rows 1..100000` | Rich table row ceiling (default 50); never truncates `--json` or `plain` |
| `--compact` | One-line status header instead of a panel |
| `gft profile` (`pf`, `config`) | Reusable JSON config up to `16 MiB` (`0600`); never stores raw secrets or consent |
| `gft skill` (`sk`) | `show`, `path`, `check`, `install -o DIR [--force]` for AI coding agents |
