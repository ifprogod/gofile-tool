# Frequently asked questions about `gofile-tool` (`0.2.4`)

Short answers first, links after. Vietnamese version: [Câu hỏi thường gặp](faq.vi.md).

## What is `gofile-tool`?

An **unofficial**, verified file-transfer CLI, Python SDK, and MCP server for gofile.io: upload, download, sync, encrypted archives, FastCDC-deduplicated backups, a local HTTP/WebDAV/S3 gateway, Git LFS, and an Agent Skill — all with stable JSON output and documented exit codes so scripts and AI agents can drive it. Not affiliated with gofile.io.

## What are the command names?

`gofile-tool` (distribution name) → CLI `gft` (preferred), aliases `gofile-tool` and `gf` → Python `import gofile_tool` → MCP server `gft-mcp` → Agent Skill `gft skill`. One implementation, four names; `gft --help` lists everything.

## How do I install it?

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version
```

Python 3.9+ for the core, 3.10+ for `[mcp]`. Extras: `[quickjs]` browser-free token minting (recommended), `[crypto]` encryption/signing, `[browser]` Playwright, `[http2]`, `[zstd]`, `[keyring]`, `[all]`. Full matrix: [installation](installation.vi.md).

## How do I authenticate without a browser?

Use `--auth-mode quickjs` (default `auto` prefers it): the website token is minted by an embedded QuickJS sandbox in about 80 ms — no Chromium, no X11. Measured total first call: ~209 ms including the script fetch. Alternative: `--auth-mode api` skips website tokens entirely. Details: [website token rotation](gofile-token-rotation.en.md).

## Where do tokens and config live?

Tokens: `--token-file FILE` (mode `0600`), `--token-pool FILE`, `--token-keyring service:account`, `GOFILE_TOKEN`, or `--token-stdin` — never raw tokens on `argv`. Config honours `XDG_CONFIG_HOME` (profiles) and `XDG_CACHE_HOME` (temp-download locks); defaults are `~/.config/gofile-tool/` and `~/.cache/`.

## Why do I get `ACCESS_DENIED` with `error-notPremium`?

Because Gofile returns that code both for tier limits **and** for content it will not confirm exists. Only `error-notPremium` *without* `401`/`403` is `PREMIUM_REQUIRED`. See the [error-code table](troubleshooting.vi.md).

## An upload died halfway. Do I re-run it?

Yes, safely — with the same `--job-dir`:

```bash
gft job-reconcile --job-dir ./upload.job --apply --auth-mode quickjs --token-file ./owner.token --json
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --resume --json
```

Never delete the journal by hand (it duplicates files remotely). Full recovery flow: [troubleshooting §6](troubleshooting.vi.md).

## What do the exit codes mean?

`2` invalid input / unsafe path / collision · `3` auth, access, not found, tier, password, expiry · `4` network, rate limit, deadline, busy · `5` partial failure or integrity · `6` schema, API, filesystem, internal, token-unavailable · `130` cancelled. Full table: [automation contract](../reference/automation_contract.md).

## Is there an MCP server for Claude / Cursor?

Yes: `gft-mcp` with up to 10 scoped tools plus one resource, `stdio` or `streamable-http`, read-root sandboxed, no delete tool by default. Setup for Claude Code, Cursor, and other MCP hosts: [MCP guide](mcp.en.md).

## Windows supported?

No. Supported targets are Linux and macOS (POSIX; `Operating System :: POSIX` / `MacOS` classifiers). Termux/Android works on builds without hard links since `0.2.3`. Windows-only need? The ecosystem list has GUI/downloader options: [ecosystem](../ecosystem/gofile-projects.md).

## How do I verify a download or upload actually matched?

`gft verify FILE --sha256 EXPECTED --json` locally; transfers compare size + MD5 with the remote and report `verified_remote` / `md5_ok`. Integrity mismatches exit `5` (`INTEGRITY_ERROR`).

## Why does my MCP call return `UNSAFE_PATH`?

MCP path arguments are **relative to the operator's read root**; absolute paths, `..`, and symlinks are rejected by design. Pass `"source": "."` or a relative subpath. Details: [MCP guide §4.1](mcp.en.md).

## Is `gft git-lfs` input validated?

Yes. Malformed JSON exits `2` (`INVALID_INPUT`); a valid JSON value that is not an object is rejected the same way; events before `init` return protocol error lines with exit `0` (Git LFS custom-transfer semantics).

## Where should I report bugs or ask questions?

GitHub issues: https://github.com/ifprogod/gofile-tool/issues — include `gft --version`, `gft doctor --local --json`, and the failing `error.code`. Never paste tokens, passwords, or direct URLs.

## Related reading

- [Upload from the command line](cli-upload.en.md) · [Python SDK](python-sdk.en.md) · [MCP server](mcp.en.md)
- [Troubleshooting](troubleshooting.vi.md) · [CLI workflows](cli-workflows.en.md) · [Ecosystem](../ecosystem/gofile-projects.md)
