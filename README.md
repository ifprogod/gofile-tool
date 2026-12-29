<p align="center">
  <img src="docs/assets/logo.svg" alt="gofile-tool" width="200">
</p>

# gofile-tool

**The verified file-transfer CLI, Python SDK and MCP server for Gofile, built for AI agents first, operators second.**

> **Tiếng Việt:** `gofile-tool` là CLI, Python SDK và MCP server truyền file có kiểm chứng cho gofile.io, viết cho AI agent trước, cho người vận hành sau. → [README tiếng Việt](README.vi.md)

[![PyPI version](https://img.shields.io/pypi/v/gofile-tool.svg)](https://pypi.org/project/gofile-tool/)
[![PyPI downloads](https://img.shields.io/pypi/dw/gofile-tool.svg)](https://pypi.org/project/gofile-tool/#history)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://pypi.org/project/gofile-tool/)
[![License](https://img.shields.io/badge/license-Apache--2.0-green.svg)](LICENSE)
[![CI](https://github.com/ifprogod/gofile-tool/actions/workflows/tests.yml/badge.svg)](https://github.com/ifprogod/gofile-tool/actions/workflows/tests.yml)
[![Docker validation](https://github.com/ifprogod/gofile-tool/actions/workflows/ci.yml/badge.svg)](https://github.com/ifprogod/gofile-tool/actions/workflows/ci.yml)

**English (default)** · [Tiếng Việt](README.vi.md) · [Documentation index](docs/README.md) · [Agent Skill](skills/gofile-tool/SKILL.md) · [Roadmap](docs/ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [Discussions](https://github.com/ifprogod/gofile-tool/discussions)

![Terminal session running gft 0.2.6: a real upload to gofile.io, a verified download, and structured JSON output](docs/assets/quickstart.gif)

*A real screen recording of `gft 0.2.6`: a live upload to gofile.io and a verified download back, captured in a single terminal session.*

## Start in 5 minutes

```bash
python -m pip install 'gofile-tool[quickjs,crypto,mcp]'

gft upload ./photos --recursive --dry-run --json     # offline plan, nothing uploaded yet
gft upload ./photos --recursive                      # journalled upload: stop and rerun to resume
gft download CONTENT_ID -o ./downloads --workers 8   # download with size and MD5 verification
```

For AI agents: `gft-mcp` (MCP server, up to 12 tools) · `gft skill install` (Agent Skill) · a bundled GitHub Action (`uses: ifprogod/gofile-tool@v1`) · every command supports `--json` and stable exit codes.

**Latest PyPI release: `0.2.7` (Python ≥3.11 project-wide) · Linux/macOS · Apache-2.0**, [release history](https://pypi.org/project/gofile-tool/#history) · [source](https://github.com/ifprogod/gofile-tool) · [issues](https://github.com/ifprogod/gofile-tool/issues)

---

## Table of contents

1. [Why gofile-tool exists](#1-why-gofile-tool-exists)
2. [Project name and scope](#2-project-name-and-scope)
3. [Features and limits](#3-features-and-limits)
4. [Comparison with other tools](#4-comparison-with-other-tools)
5. [Credits](#5-credits)
6. [Requirements](#6-requirements)
7. [Installation](#7-installation)
8. [Quick start](#8-quick-start)
9. [Tokens, ownership, passwords, proxy](#9-tokens-ownership-passwords-proxy)
10. [Downloads, filters, batch](#10-downloads-filters-batch)
11. [File and directory uploads](#11-file-and-directory-uploads)
12. [Journal, resume, dedup](#12-journal-resume-dedup)
13. [Bandwidth, retries, timeouts, cancellation](#13-bandwidth-retries-timeouts-cancellation)
14. [Management commands](#14-management-commands)
15. [JSON, exit codes, language (i18n), agents](#15-json-exit-codes-language-i18n-agents)
16. [Python SDK](#16-python-sdk)
17. [MCP stdio server](#17-mcp-stdio-server)
18. [Security](#18-security)
19. [Project layout](#19-project-layout)
20. [Testing](#20-testing)
21. [Building and PyPI releases](#21-building-and-pypi-releases)
22. [Troubleshooting](#22-troubleshooting)
23. [Documentation and license](#23-documentation-and-license)
24. [Terminal and performance](#24-terminal-presentation-and-performance)
25. [Queue and further guides](#25-persistent-queue-and-further-guides)
26. [Presentation and command discovery](#26-presentation-and-command-discovery)
27. [Profiles and CLI configuration](#27-profiles-and-cli-configuration)
28. [Disposable batch download checks](#28-disposable-batch-download-checks)
29. [Streaming, encrypted archives, sync, dedup, clone and Agent Skill](#29-streaming-encrypted-archives-sync-dedup-clone-and-agent-skill)
30. [Development history 0.2.3–0.2.4](#30-development-history-023024)

---

## 1. Why gofile-tool exists

At first I needed one very specific thing: **a CLI an AI agent could call whenever it had to download or upload a file on Gofile**.
I tried every tool I could find. Most of them failed in one of five ways:

1. **One direction only.** Most are downloaders; the rest only upload. An agent needs both directions in one tool with one authentication model.
2. **Broken the moment Gofile changed authentication.** Many scripts read a static `X-Website-Token` from `config.js`. When Gofile moved to a dynamically generated browser-side token in 2026, they started returning `error-notPremium` or went silent; one project had to put “BROKEN” at the top of its README.
3. **Blocked or paywalled at the basic step.** Some tools state in their README that listing, downloading and searching require a Premium account; others only run once you have hand-copied a token from a browser.
4. **Unusable by an agent.** Interactive menus, password prompts, colour-only progress bars, no stable JSON, no exit codes: an agent cannot answer a terminal prompt and cannot parse the result.
5. **Tied to a real browser.** Some tools drive Chromium through Playwright to upload, while containers and CI runners have no browser.

I got frustrated enough to write my own, and I wrote it **for agents first, for humans second**. That produced the four principles gofile-tool still follows:

- **Agent-first.** Every command is non-interactive, returns JSON against a stable schema with `--json`, exits with a documented code, and offers an offline plan (`--dry-run`) before touching the network.
- **Resilient to service changes.** `websiteToken` authentication runs in an embedded QuickJS sandbox (no browser), with `api` and `browser` fallbacks; transfers keep a journal so you can stop and rerun.
- **Verify, never guess.** Downloads check size and MD5; uploads hash SHA-256/MD5; `gft verify` checks the SHA-256 of a downloaded file.
- **No bypassing.** The tool only does what your account is allowed to do: it does not circumvent private, password, Premium or quota restrictions.

The journey so far: `0.1.0` (09/2026) → `0.2.0` (11/2026) → `0.2.4` → `0.2.5` (12/2026) → `0.2.6` (12/2026) → `0.2.7` (12/2026). Per-release details live in the [CHANGELOG](CHANGELOG.md) and the [development history section](#30-development-history-023024).

## 2. Project name and scope

| Name | Meaning |
|---|---|
| `gofile-tool` | PyPI distribution and full CLI command |
| `gft` / `gf` | Short commands (`gf` kept for compatibility) |
| `gofile_tool` | Python import namespace (`Gofile`, `GofileError`, `TokenPool`) |
| `gft-mcp` | MCP stdio server entrypoint (extra `[mcp]`) |
| `gft skill` (`sk`) | Inspect, validate, and install the bundled official Agent Skill |

This is an **unofficial client**, not endorsed by Gofile. It never bypasses
private/password/Premium/frozen gates or account limits, access is
**server-authoritative**.

## 3. Features and limits

### Technical overview

`gofile-tool` downloads, uploads, backs up via FastCDC deduplication (`gft repo`), synchronizes, streams over UNIX pipes, packs Reed-Solomon & `GFTENC02`-encrypted archives, serves HTTP 206 / WebDAV / S3 local gateways (`gft serve`), acts as a Git LFS custom transfer agent (`gft git-lfs`), deduplicates, clones, and manages Gofile content **you own or are allowed to access**, returning stable JSON for automation and AI agents. Short command: **`gft`**; **`gofile-tool`** and **`gf`** run the same implementation. Includes **Python SDK v3** (`Gofile` & `AsyncGofile`), an operator-scoped **MCP v2 server** (`gft-mcp`, up to 12 tools + `gofile://` resources over `stdio`, `streamable-http` or legacy `sse`), and a **bundled official Agent Skill** (`gft skill` / `skills/gofile-tool/SKILL.md`).

> **Integration:** use JSON/JSON Schema for scripts and applications, `gft-mcp` for MCP hosts, and `gft skill` for Claude Code / Codex / Cursor / Arena Agent workflows. See [testing scope](#20-testing) before choosing a deployment platform.

| Area | Capability (`0.2.7`) |
|---|---|
| Fast auth & TokenPool | Embedded `QuickJS` sandbox, ~80 ms script evaluation (`--auth-mode quickjs` / `auto`, `64 MiB` RAM cap, zero browser needed), Chromium (`browser`), `api`, and `--token-pool FILE` 429 auto-rotation + pooled `quota` |
| HTTP & Download | Keep-alive `HTTPAdapter(64, 1024)`, size/MD5 checks, `--workers 1..1024`, parallel HTTP `Range` `--segments 1..128` (`os.pwrite`), identity partials, atomic publish |
| File & Tree Upload | `1 MiB` streaming read chunks (`16x` fewer syscalls), `--upload-region fastest` prober, recursive uploads up to the `10,000,000`-file ceiling (~`2 KiB` RAM per planned file) with `--upload-workers 1..256` & multi-core hashing |
| Journals & Reconcile | Both atomic JSON (`<=512 MiB`) and **O(1) SQLite WAL** (`--journal-backend sqlite`), plus `gft job-reconcile --apply` (`--resume --reconcile`) |
| Streaming & Archives | `stream-upload` (`su`) / `stream-download` (`sd`) over `stdin`/`stdout` (zero temp disk); `archive-upload` (`au`) / `archive-download` (`ad`) (`.tar.gz` + `GFTENC01` + `SafeTarExtractor`) |
| Pack & Encryption | Zero-disk `_SliceStream` `pack-upload` (`pu`, `ceil(size / --chunk-size)` parts, no part-count cap) / `pack-download` (`pd`); `encrypt` (`enc`) / `decrypt` (`dec`) `GFTENC01` AES-256-GCM |
| Sync, Dedup & Clone | Incremental `(size, md5)` `sync` (push replaces the superseded remote copy, `--pull` picks the newest duplicate, `--mirror --yes`, `--bidirectional`), `dedup` remote duplicate audit/prune, and zero-bandwidth server-side `clone` |
| Queue & Check | First-class `gft queue` (`1,000,000` jobs, parallel `drain --jobs 1..128`) and `gft check` (`1..256` jobs, `<=4096` combined workers) |
| i18n, SDK v3, MCP & Skill | English/Vietnamese messages (`--lang vi`, `GFT_LANG`); Python SDK v3 (`Gofile`, `AsyncGofile` HTTP/2, `with Gofile(...)`, `progress_callback`); `gft-mcp` (up to 12 tools, 4 resources, 3 prompts, `stdio` / `streamable-http` / legacy `sse`; opt-in bearer auth and transfer progress notifications on HTTP transports); `gft skill` |
| Repo, Gateways & Expansion | FastCDC deduplicated repository `gft repo` (`init`/`backup`/`snapshots`/`restore`/`check`), local gateway `gft serve` (HTTP 206 / WebDAV / S3), `gft git-lfs`, `gft watch`, `gft lifecycle`, `gft tui`, `GFTENC02`/`GFTENC03`, Ed25519 signatures, `backup-run`/`schedule`/`schedule-recipe`/`daemon`/`plugin-list`/`controlplane-user-add`/`audit-verify`/`webui` (read-only journal dashboard), `history` |
| Policy & Guardrails | Declarative `gft.policy.toml` applied before every command: `deny`, `max_bytes_per_run` (upload/transfer/pack/archive share one budget), `require_dry_run_first`, `allow_overwrite=false`; unknown keys fail closed; `POLICY_DENIED` exit `3`; `GFT_POLICY_BYPASS=1` is audit-logged |

Known limits: MCP runs over local `stdio`, `streamable-http` or legacy `sse` (loopback by default, with DNS-rebinding protection and opt-in bearer auth) and never exposes delete or publish tools; `gft daemon run` executes an operator-supplied schedule loop but never auto-starts or manages a service (`sync`, `queue drain`, and `check` also run explicitly or via cron/systemd); `/contents/restore` and `/contents/recycle` remain experimental and are pinned by response-shape contract tests. See [testing scope](#20-testing) for platform validation.

## 4. Comparison with other tools

The table below compares `gofile-tool` with the most popular Gofile tools I could find, **by capability only**, deliberately no star counts or dates, so nothing here goes stale. Details of third-party projects are not audit-verified; before treating any figure as current, check the [Gofile tool ecosystem](docs/ecosystem/gofile-projects.md), which records snapshot dates and collection criteria. Every third-party project belongs to its own authors.

| Project | Language · Licence | What it does | Strengths | When to choose it |
|---|---|---|---|---|
| **gofile-tool** (this project) | Python · Apache-2.0 | CLI + SDK + MCP server + Agent Skill: upload, download, sync, backup, encryption, local gateways | Stable JSON, exit codes, non-interactive, journal/resume, verification, QuickJS without a browser | When an agent or script must automate both directions |
| [rclone](https://github.com/rclone/rclone) (`backend/gofile`) | Go · MIT | Sync, copy and mount across 70+ backends, Gofile included | Mature sync ecosystem: `rclone mount`, `crypt`, `bisync` | When you need to sync Gofile with other services or mount it as a drive |
| [ltsdw/gofile-downloader](https://github.com/ltsdw/gofile-downloader) | Python · GPL-3.0 | Downloads one link or a file of URLs, with password | A single script run with `uv run`, nothing to install | When you only need a quick download of a public link and want no package |
| [rkwyu/gofile-dl](https://github.com/rkwyu/gofile-dl) | Python · MIT | Downloads whole folders, batch, custom destination | Small (417 lines), regression tests, clear legal boundary | When you want a small downloader you can audit yourself |
| [Lysagxra/GoFileDownloader](https://github.com/Lysagxra/GoFileDownloader) | Python · GPL-3.0 | Downloads public and password-protected albums, concurrently, in batch | Progress bar, recreates the folder tree, logs failed URLs | When you want to download a password-protected album with visual progress |
| [martadams89/gofile-dl](https://github.com/martadams89/gofile-dl) | Python · MIT | CLI + web app + Docker for folder downloads | Web interface, task management, pause/resume, sync mode | When you want a web UI to manage downloads |
| [Sushrut1101/GoFile-Upload](https://github.com/Sushrut1101/GoFile-Upload) | Bash · no licence | Uploads a single file | 27 lines, needs only `curl` and `jq` | When the server is minimal and you only need to upload one file |
| [sim0n00ps/GoFile-DL](https://github.com/sim0n00ps/GoFile-DL) | C# · no licence | Menu-driven download of password-protected albums | A Windows `.exe`, no Python needed | When you need a GUI on Windows (gofile-tool does not support Windows yet) |
| [Alyetama/Gofile](https://github.com/Alyetama/Gofile) (`gofilepy`) | Python · MIT per PyPI | Upload wrapper and CLI | `pip install gofilepy`, one `gofile <path>` command | When you only need uploads from Python or a CLI |
| [partiallywritten/Gofile2](https://github.com/partiallywritten/Gofile2) | Python · MIT | Asynchronous API wrapper | Clean API (`async with Gofile()`), states the Premium requirement | When you need a minimal asynchronous Python library |
| [gautamajay52/pygofile](https://github.com/gautamajay52/pygofile) | Python · MIT | Asynchronous wrapper | Simple API, `pip install pygofile` | When you accept an unmaintained project (last commit 2021) |
| [totallynotdavid/megaloader](https://github.com/totallynotdavid/megaloader) | Python · Apache-2.0 | Extracts file metadata from many services (GoFile, Bunkr, PixelDrain, Cyberdrop…) | Multi-service, separates metadata from transfer | When you need direct links from several different services |
| [m0bb1n/gofilepy](https://github.com/m0bb1n/gofilepy) (`gofilepy-api`) | Python · MIT | REST API wrapper | Ships a complete API reference | When you need a synchronous Python library with docs |
| [steewbsd/gofilego](https://github.com/steewbsd/gofilego) | Go · MIT | Upload library and `gofilego-upload` binary | Small, easy to embed in Go programs | When a Go application only needs uploads |
| [alexmi256/gofile-uploader](https://github.com/alexmi256/gofile-uploader) | Python · MIT | Parallel uploader written with `asyncio` | Clear configuration, retries | Reference only: its README says **BROKEN** since 03/2026 after Gofile changed the website token |
| [fdkevin0/gofile-dl-rs](https://github.com/fdkevin0/gofile-dl-rs) | Rust · MIT | CLI and web downloader | Single binary, `#![forbid(unsafe_code)]` | When you do not want to install Python |
| [Ognisty321/gofile-cli](https://github.com/Ognisty321/gofile-cli) | Bash · MIT | Bash CLI: upload, download, folder management, search, direct links | No Python, many management commands | When you want a pure-Bash CLI on a server |
| [garnajee/gofilepy](https://github.com/garnajee/gofilepy) | Python · MIT | Library and CLI | Streaming uploads for very large files, JSON output | When you need a Python library with JSON output |
| [911218sky/gofile-skill](https://github.com/911218sky/gofile-skill) | Python/Bash · MIT | Agent skill: guest token, upload, quota, REST reference | Ready-made for agents, simple shell scripts | When an agent only needs guest uploads and quota checks |

### When to use gofile-tool, and when not to

| Situation | Use gofile-tool? | Use instead |
|---|---|---|
| An agent, cron job or CI needs upload **and** download with JSON results, exit codes and no prompts | ✅ | — |
| You need an MCP server or Agent Skill for Claude Code, Codex, Cursor or Arena Agent | ✅ | — |
| Large jobs need journals, resume, post-crash reconciliation and MD5/SHA-256 verification | ✅ | — |
| Deduplicated backups, two-way sync, encrypted archives, local WebDAV/S3 gateways | ✅ | — |
| You only download one public link and want to install nothing | ❌ | `ltsdw/gofile-downloader` or `rkwyu/gofile-dl` |
| You only upload one file from a minimal server (with `curl` and `jq`) | ❌ | `Sushrut1101/GoFile-Upload` |
| You want a web interface to manage downloads | ❌ | `martadams89/gofile-dl` |
| You need a GUI on Windows | ❌ | `sim0n00ps/GoFile-DL` — gofile-tool does not support Windows yet |
| You need downloads from several services (Bunkr, PixelDrain, Cyberdrop…) | ❌ | `totallynotdavid/megaloader` |
| You need to mount Gofile as a drive or sync it with other services | ❌ | `rclone` |
| You only need a small Python library to embed in an application | ❌ | `m0bb1n/gofilepy`, `partiallywritten/Gofile2` |
| You do not want to install Python | ❌ | `fdkevin0/gofile-dl-rs` (Rust) or `Ognisty321/gofile-cli` (Bash) |
| You want content you are not allowed to access, or to exceed Gofile's limits | ❌ | No tool in this table can do that |

## 5. Credits

`gofile-tool` is an independent implementation, it is not a fork or a port of any project below.
These projects are the **references and inspiration** I drew on while designing gofile-tool: how they frame the problem,
how they package it, and the lessons about what not to do. Each project keeps its authors' copyright and licence; if
gofile-tool is useful to you, please give them a star.

| Project | Author / owner | Licence | What gofile-tool learned |
|---|---|---|---|
| [rclone](https://github.com/rclone/rclone) — `backend/gofile` | rclone | MIT | A Gofile client can plug into a whole sync ecosystem: pacing, directory cache, MD5 hashing |
| [ltsdw/gofile-downloader](https://github.com/ltsdw/gofile-downloader) | ltsdw | GPL-3.0 | Minimalism: one script run with `uv run` is enough to fetch an album — and the reverse lesson: without JSON or exit codes an agent cannot use it |
| [rkwyu/gofile-dl](https://github.com/rkwyu/gofile-dl) | ray (rkwyu) | MIT | Stating the legal boundary up front (“only download content you are allowed to”) and keeping regression tests for a very small tool |
| [Lysagxra/GoFileDownloader](https://github.com/Lysagxra/GoFileDownloader) | Lysagxra | GPL-3.0 | Logging failed URLs for retry, recreating the folder tree, a clear progress bar |
| [martadams89/gofile-dl](https://github.com/martadams89/gofile-dl) | Martin Adams | MIT | Publicly documenting the 2026 `error-notPremium` cause and how Gofile changed `X-Website-Token`; a web UI with Docker for people who do not live in a terminal |
| [Sushrut1101/GoFile-Upload](https://github.com/Sushrut1101/GoFile-Upload) | Sushrut1101 | no licence | 27 lines of Bash with `curl` and `jq` are enough to upload — and the origin of many upload forks |
| [sim0n00ps/GoFile-DL](https://github.com/sim0n00ps/GoFile-DL) | sim0n00ps | no licence | Interactive menus and a `.exe` are a reasonable approach for Windows users |
| [Alyetama/Gofile](https://github.com/Alyetama/Gofile) (`gofilepy`) | Mohammad Alyetama | MIT per PyPI | One `gofile <path>` command is enough for everyday uploads |
| [partiallywritten/Gofile2](https://github.com/partiallywritten/Gofile2) | Hirusha Himath | MIT | A clean asynchronous API (`async with Gofile()`) and an honest note that most endpoints need Premium |
| [gautamajay52/pygofile](https://github.com/gautamajay52/pygofile) | Gautam Kumar | MIT | The first asynchronous wrapper I read; also an example of a library not keeping up with the service (last commit 2021) |
| [totallynotdavid/megaloader](https://github.com/totallynotdavid/megaloader) | totallynotdavid | Apache-2.0 | Separating metadata extraction from the transfer itself, and a plugin design for many services |
| [m0bb1n/gofilepy](https://github.com/m0bb1n/gofilepy) | m0bb1n | MIT | Shipping a complete API reference with the library |
| [steewbsd/gofilego](https://github.com/steewbsd/gofilego) | Daniel Pérez | MIT | A small Go library with a standalone upload binary |
| [fdkevin0/gofile-dl-rs](https://github.com/fdkevin0/gofile-dl-rs) | FDKevin | MIT | `#![forbid(unsafe_code)]` and a single binary for both CLI and web |
| [Ognisty321/gofile-cli](https://github.com/Ognisty321/gofile-cli) | Ognisty321 | MIT | A full Bash CLI proving that folder management, search and direct links do not need Python |
| [garnajee/gofilepy](https://github.com/garnajee/gofilepy) | Garnajee | MIT | Streaming uploads for very large files and a JSON mode for pipelines |
| [911218sky/gofile-skill](https://github.com/911218sky/gofile-skill) | Chiu Chun-Hsien | MIT | Packaging knowledge for agents as a skill: `SKILL.md` plus shell scripts |
| [alexmi256/gofile-uploader](https://github.com/alexmi256/gofile-uploader) | Alex Mihailescu | MIT | A valuable lesson: one Gofile change (the website token) was enough to stop a healthy uploader |
| [londarks/Unofficial-gofile.io-API-Documentation](https://github.com/londarks/Unofficial-gofile.io-API-Documentation) | Gabriel (londarks) | MIT per README badge | Community API documentation to cross-check endpoints when the official docs were thin |
| [Gofile](https://gofile.io/api) | WOJTEK SAS (Gofile) | — | Gofile's public API is the foundation of every client; gofile-tool is an unofficial client and is not endorsed by Gofile |

Thanks as well to every project in the [full ecosystem list](docs/ecosystem/gofile-projects.md): including the small,
unlicensed or unmaintained ones, for showing me how many ways there are to solve this problem.

## 6. Requirements

- Operating systems: **Linux and macOS** (POSIX). Windows is not supported yet ([help wanted · #94](https://github.com/ifprogod/gofile-tool/issues/94) — PRs and testers welcome): the runtime relies on POSIX descriptors (`dir_fd`, `os.pwrite`, `os.fchmod`) and POSIX symlink semantics.
- Python **3.11+** (the new minimum for the full project, including `[mcp]`).
- Recommended: `gofile-tool[quickjs,crypto]` for embedded website-token generation without a 300 MB browser download (QuickJS script evaluation ~80 ms; the first call is ~210 ms including the script download) and `GFTENC01` AES-256-GCM encryption.
- Optional `--auth-mode browser` requires extra `[browser]`, Playwright Chromium, and OS libraries.
- Read access to upload sources; write access to output/job directories, on POSIX the download directory must be owned by you and **not group/world writable**; runtime lockfiles live cleanly in `/tmp/gft-locks-{uid}`.
- Network for remote operations; `doctor --local`, `upload --dry-run`, `job-status`, `history`, `clean-locks`, `verify`, `encrypt`/`decrypt`, `skill`, `commands`, `examples`, `schema`, `completion` are **offline**.

## 7. Installation

```bash
# Recommended install (QuickJS + AES-256-GCM Crypto + MCP):
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version

# Optional Chromium browser install if you use --auth-mode browser:
python -m pip install --upgrade 'gofile-tool[browser,quickjs,crypto,mcp]'
python -m playwright install chromium
```

Alternative installers:

```bash
pipx install 'gofile-tool[quickjs,crypto,mcp]'   # isolated CLI environment
brew tap ifprogod/gofile-tool && brew install gofile-tool   # Homebrew (macOS/Linux)
```

## 8. Quick start

![Terminal session running gft 0.2.6: a real upload to gofile.io, a verified download, and structured JSON output](docs/assets/quickstart.gif)

```bash
gft info CONTENT_ID --json
gft dl CONTENT_ID -o ./downloads --workers 4 --json
gft tree CONTENT_ID --json
gft upload ./photos --recursive --dry-run --include '*.jpg' --json
gft doctor --json          # reports missing browser instead of failing
```

Aliases: `i`/`ls` → `info`, `dl` → `download`, `up` → `upload`, `rm` → `delete`.
Command-specific help is available with `gft help upload` or `gft upload --help`.

New here? Follow the [five-minute quickstart](https://ifprogod.github.io/gofile-tool/guides/quickstart/) — install, upload one file, download it back — or keep the [one-page cheat sheet](https://ifprogod.github.io/gofile-tool/guides/cheatsheet/) of the 10 everyday commands at hand.

## 9. Tokens, ownership, passwords, proxy

Create a guest or sign in using an existing account API token:

```bash
gft guest --export-token ./guest.token --json
gft login --export-token ./account.token --json  # paste the token at a hidden prompt
gft account --token-file ./account.token --json
gft upload ./document.pdf --token-file ./guest.token --json
```

Get your account token from your Gofile profile. Login validates the token with
the API before saving; it is not OAuth, password login, or a new API key. In
non-interactive use supply `GOFILE_TOKEN` from a secret manager or `--token-file`.
If `GOFILE_TOKEN` is already set, login uses it instead of prompting; unset it to
paste a different token interactively.
Token input must be a regular file (no final symlink) and inaccessible to
group/others (`chmod 600 FILE`).
`--token-file` overrides `GOFILE_TOKEN`. Raw token arguments are not accepted by
the CLI. Use `--token-file`, `GOFILE_TOKEN`, or `--token-stdin` (one private stdin
line; the supervised worker receives the secret in its stdin JSON request, not argv or its environment; `--token-stdin` cannot be combined with `--token-file`, `--token-pool`, `--token-keyring`, or `GOFILE_TOKEN`). `guest` explicitly creates a new account,
ignores `GOFILE_TOKEN`, and rejects token files.
Tokens grant account access; never put them in logs, chat or source control.

- The CLI has no raw-token argv option. Prefer a private `--token-file`, a secret-manager
  injected `GOFILE_TOKEN`, or `--token-stdin` for a piped one-line secret.
- Guest single-file uploads **require** `--export-token FILE` (create-only, 0600
  on POSIX) so management credentials survive. Re-running with an existing file
  fails with `COLLISION` and guidance: remove it, pick another path, or pass
  **`--force`** to overwrite deliberately. `upload --dry-run` never creates it.
  With `--force`, the new token is staged and atomically replaces the destination;
  initialization failures preserve the old file and symlink destinations are rejected.
  An abrupt kill can leave sensitive `.gft-token-*` staging files; inspect and
  remove only your own. Power-loss durability is not guaranteed.
- Directory uploads (`--recursive`) require an owner token and `--folder-id`.
- Passwords: pass the **variable name** via `--password-env`; never a literal.
- `info` supports page/page-size, sort-field/direction, content-filter and max-depth. Each response is one server page; listing filters do not apply to tree/download.
- `--proxy`/`GOFILE_PROXY`: explicit HTTP/HTTPS/SOCKS5/SOCKS5H with host and port;
  explicit proxy is exclusive (no silent fallback).

## 10. Downloads, filters, batch

```bash
gft dl CONTENT_ID -o ./downloads -w 16 --segments 8 --auth-mode quickjs \
  --include '*.jpg' --exclude '*thumbnail*' \
  --min-size 1024 --max-size 10485760 --max-files 500 --json
gft batch ./targets.txt -o ./downloads --workers 8 --auth-mode quickjs --json
cat ./targets.txt | gft batch - -o ./downloads --workers 8 --auth-mode quickjs --json
```

- Up to **`1..1024` workers** (`-w`) and **`1..128` HTTP `Range` segments** (`--segments`, `>=1 MiB` per segment via `os.pwrite`).
- `--resume-segments` persists the `.part.gftseg` bitmap; `--adaptive-schedule` shrinks segment concurrency when throughput collapses (a failed segment is requeued once); `--region-probe` downloads from the lowest-latency store host (host rewrite only, no mid-transfer failover).
- `--use-cache` reuses verified blobs from the content-addressed cache (`~/.cache/gofile-tool/blobs`, `--cache-size` LRU quota, default `5G`, env `GFT_CACHE_MAX_BYTES`); `--adaptive-rate` paces requests with AIMD.
- One glob per `--include`/`--exclude` (POSIX relative paths, case-sensitive), `--max-files` default **`10,000,000`**.
- Destination collisions fail loudly (`COLLISION`); `--refresh-links` refreshes denied links at most once per file.
- Batch lists (`targets.txt` or `-` for `stdin`): UTF-8, `#` comments, max **`1,000,000` targets**, **`8,192` characters per line**.

## 11. File and directory uploads

```bash
gft upload ./document.pdf --folder-id FOLDER_ID --upload-region fastest --auth-mode quickjs --token-file ./account.token --json
gft up ./photos --recursive --dry-run --include '*.jpg' --json
gft up ./photos --recursive --folder-id FOLDER_ID --job-dir ./transfer-jobs/photos --journal-backend sqlite --upload-workers 32 --auth-mode quickjs --token-file ./account.token --json
```

- Sources are guarded regular files streamed in **`1 MiB`** chunks; `--upload-region fastest` probes the lowest-latency upload endpoint.
- Offline plans scan up to **`10,000,000` entries** and depth **`1024`**.
- Durable jobs support **`<=10,000,000` files** via `--journal-backend sqlite` (O(1) WAL) or `json` (`<=512 MiB`), multi-core SHA-256 + MD5 preflight hashing, and **`--upload-workers 1..256`**.

## 12. Journal, resume, dedup

`JOB_DIR/state.part.json` or `JOB_DIR/state.sqlite3`, atomic, versioned, token-free. `gft job-status --job-dir DIR` returns the whole decoded snapshot; `--summary` returns only the directory count, file count, files per state, and `inflight`, so a million-file SQLite journal stays inspectable without reading a file row. Interrupted `inflight` mutations are reconciled safely via **`gft job-reconcile --job-dir DIR --apply`** (or `--resume --reconcile`) across up to `1,000,000` remote metadata pages. Global folder duplicate auditing and pruning is available via **`gft dedup FOLDER_ID --recursive [--apply --yes]`**. Pack uploads keep their own per-source resume journal: re-running the same `pack-upload` re-verifies every recorded part and uploads only what is missing or changed; `--no-resume` forces a fresh full upload.

## 13. Bandwidth, retries, timeouts, cancellation

| Flag | Default | Scope (`0.2.7`) |
|---|---:|---|
| `--limit-rate` / `--rate` | 0 | Shared bytes/second per client |
| `--timeout` / `-t` | 30 | Per HTTP call |
| `--deadline` | 7200 s for transfers; 300 s otherwise | Hard CLI watchdog; SDK default remains 300 s |
| `--retries` / `-r` | 2 | **`0..100`**; GETs + automatic `--token-pool` rotation on HTTP `429` |
| `--workers` / `-w` | 4 | Download / sync / pack workers, **`1..1024`** |
| `--segments` | 1 | Parallel HTTP `Range` segments per file, **`1..128`** |
| `--upload-workers` | 1 | Parallel recursive upload workers, **`1..256`** |

## 14. Management commands

Owner scope required (except `servers`); Premium/feature gates are server-authoritative. Use `--value` **or** `--value-file`, never both.

`move` (`PUT /contents/move`) requires a Premium account on gofile.io: guests get HTTP 401 `error-notPremium` → `ACCESS_DENIED` (rc 3); in the 2026-12-13 live pass a guest account also got `401 error-notPremium` for `copy` and `search`. `public --private` makes already-public content private again. The parent folder decides access: a file inside a public folder stays readable and downloadable by other accounts even when it was never published or was made private again with `public FILE_ID --private`; make the parent private or move the file out to hide it.

| Command | Example |
|---|---|
| `quota` | `gft quota --token-file ./account.token --auth-mode quickjs --json` (or `--token-pool`) |
| `account` / `servers` | `gft account --token-file ./account.token --json` |
| `mkdir` / `rename` / `set` | `gft mkdir ROOT_FOLDER_ID --value '"Photos"' --json` |
| `copy` / `clone` / `move` | `gft clone SHARE_CODE --destination FOLDER_ID --json` |
| `dedup` (`dd`) | `gft dedup FOLDER_ID --recursive --apply --yes --json` |
| `import` / `search` | `gft search FOLDER_ID --query photo --json` |
| `public` / `delete` (`rm`) | `gft delete FILE_ID --yes --json` |
| `direct-link` / `update-link` / `delete-link` | `--value '{}'`, `--link-id`; destructive needs `--yes` |
| `reset-token` | `gft reset-token --token-file ./account.token --yes` (revokes the current token immediately; no replacement is issued) |
| `clean-locks` | `gft clean-locks ./downloads --json` |
| `history` | `gft history ./big.iso --root ~/.local/state/gofile-tool --json` (read-only join over every job journal) |
| `restore` / `empty-recycle` | Experimental endpoints (carry compatibility warnings) |

Management results omit `auth` fields that may contain credentials. Direct URLs
are still returned and should be treated as sensitive. Some legacy server/recycle
operations are not confirmed in the current public API; see the
[API compatibility guide](docs/guides/gofile-api-compatibility.vi.md).

Attributes: `name`, `public`, `password`, `expiry`, `tags`, `description`,
`modTime`. Utilities: `verify`, `schema`, `completion bash|zsh|fish`.

## 15. JSON, exit codes, language (i18n), agents

Auto output: Rich on a TTY, JSON when piped. Check defaults to JSON in both cases.
Use `--json` for automation
(`--format auto|json|plain|rich`, `--no-color`). Envelope schema: `gft schema --json`.

| Exit | Meaning |
|---:|---|
| 0 | Success |
| 2 | Invalid input/path, `COLLISION`, `UNSAFE_PATH` |
| 3 | Auth/access, not-found, password, expiry/frozen/Premium |
| 4 | Network, rate limit, deadline, busy |
| 5 | Partial or integrity failure |
| 6 | Schema/internal/filesystem/provider/worker |
| 130 | Cancelled |

**Message language:** `--lang vi|en` or `GFT_LANG` (priority: flag > env >
default `en`). `error.message` and `warnings` are translated; `error.code`,
`http_status`, `api_status` and all data fields are not. To avoid reflecting
server-controlled secrets, `api_status` is preserved only for the fixed labels
`ok`, `error-rateLimit`, `error-notPremium`, `error-token`, `error-wrongToken`,
`error-accountId`, `error-notFound`, `error-notOwner`, `error-owner`, and
`error-limits`. Other statuses are not echoed: `api_status` is `null`, and the
message says the status is unrecognized. Owner and quota statuses are classified
as non-retryable `ACCESS_DENIED`, even with HTTP 200; this changes behavior for
consumers of those statuses or unknown raw labels. SDK:
`gofile_tool.i18n.set_language("vi")`.

The frontend commands `check`, `profile`, `commands` and `examples` do not accept
`--lang`; column labels are independent of message-language selection.

## 16. Python SDK

The package ships a PEP 561 marker and Python SDK v3 (`with Gofile(...) as client:`, `TokenPool`, `progress_callback`, streaming, archives, sync, dedup, and cloud clone). Older documents and `examples/sdk_v2_workflows.py` call the same API “SDK v2”:

```python
import io
from gofile_tool import Gofile, GofileError, TokenPool, i18n

i18n.set_language("en")
pool = TokenPool(["token_primary", "token_backup"])

with Gofile(
    token_pool=pool,
    auth_mode="auto",
    timeout=20,
    deadline=600,
    progress_callback=lambda chunk, total: None,
) as client:
    try:
        quota = client.quota()
        files = client.download("CONTENT_ID", "downloads", workers=16, segments=8)
        client.stream_upload(io.BytesIO(b"hello"), "note.txt", folder_id=quota["root_folder"])
        dedup_report = client.dedup(quota["root_folder"], recursive=True, apply=False)
    except GofileError as error:
        print(error.code, error.retryable, error.as_dict()["message"])
```

## 17. MCP stdio server

Real MCP via MCP Python SDK 2.4.x, `gft-mcp` (Python ≥ 3.11, extra `[mcp]`). Supports `--auth-mode quickjs` (zero browser needed), the `stdio` (default), `streamable-http`, or legacy `sse` transport (HTTP transports accept opt-in bearer auth and can report transfer progress), and up to **12 operator-gated tools**, four resources (one of them the content-preview template) and three prompts:
- Always registered (offline): `gofile_plan_upload` (`<=10,000,000` files), `gofile_job_status` (`directory` or `job_dir`, JSON & SQLite WAL).
- With `--allow-network` + `GOFILE_TOKEN`: `gofile_info` (paginated `page`, `page_size`).
- With `+ --allow-tree`: `gofile_tree` (recursive file listing with `include`/`exclude`).
- With `+ --allow-account`: `gofile_quota` and read-only `gofile_dedup` (`apply=False`).
- With `+ --allow-pack`: `gofile_pack_inspect` (remote `.gftpack.json` manifest, Merkle digest, Reed-Solomon healability).
- With `+ --allow-repo`: `gofile_repo_snapshots` (FastCDC snapshot listing; `key_env` for an encrypted repository).
- With `+ --download-root`: `gofile_download` (`1..1024` workers, `1..128` segments).
- With `+ --allow-upload --upload-folder-id UUID`: `gofile_upload` (`public=False`).
- With `+ --allow-resources`: the read-only `gofile://content/{code}` preview (`<= 64 KiB`).

Roots and permissions are operator startup policy; no delete/publish tools. `--scope` restricts the server to granted scopes, `--max-result-bytes` and `--max-concurrent` bound every call, and a loopback HTTP bind validates `Host` (`421`) and `Origin` (`403`). `tools/list` publishes `GofileToolMCPResultV1` for the `ok/data` or `ok/error` envelope; read-only tools carry advisory `readOnlyHint`/`idempotentHint` annotations, not access grants. The `data` payload remains tool-specific. See the [MCP guide](docs/guides/mcp.md).

## 18. Security

- Operate only on permitted data; never bypass entitlements.
- Keep tokens/passwords out of source, argv, logs and packages.
- Directory-descriptor anchoring and no-follow on POSIX; Windows is not supported yet and has no equivalent protection.
- MD5 is for provider compatibility, not authenticity or collision resistance.
  For trustworthy verification, compare an independently obtained SHA-256 with
  `gft verify FILE --sha256 HASH`. SHA-256 also backs local integrity.
- Advisory locks do not stop a same-privilege process from misbehaving. On POSIX, runtime locks live in `{tempdir}/gft-locks-{uid}` (`0700`), so destination directories hold no `.gft-lock-*` files; `gft clean-locks [DIRECTORY]` removes only unheld locks and reports the still-busy count.
- Chromium sandbox stays enabled by default; `--browser-no-sandbox` is a
  dangerous opt-in for isolated containers only.
- Docker's default seccomp may block the required browser user namespaces; see
  `docker/README.md` for a reviewed opt-in profile and its security trade-offs.

Read [SECURITY.md](SECURITY.md) before unattended runs.

## 19. Project layout

`src/gofile_tool/`, `279` runtime modules in `45` packages: `api/`, `authentication/`,
`filesystem/`, `transfers/` (including `crypto/`, `envelope/`, `archive/`, `pack/`, `repo/`,
`sync/`, `upload_tree/`, `download_worker/`), `jobs/`, `gateways/`, `storage/`, `cli/`,
`integrations/` (`git_lfs.py`, `mcp/`), `client/`, `i18n/`, `controlplane/`, `plugins/`,
`observability/`, `webui/`, `skill/`, `async_client.py`, `core.py`, `errors.py`, `schema.json`.
`tests/`, `341` modules: unit (`275`), contract (`31`), security (`21`), integration (`14`),
plus `fixtures/` and `support/`. `tools/`, `dev.py`, `quality/` checks, benchmarks and
provenance, and opt-in `smoke/` tests. `typings/`, stubs for `requests-toolbelt`.
`docs/`, reference, guides, development, release. `examples/`, CLI subprocess and SDK samples.

## 20. Testing

Run `python tools/dev.py check` for the full contributor quality gate. See the
[developer workflow](docs/development/workflow.md) for setup and individual tasks.

```bash
python -m pip install -e '.[dev,all]'
python -m pytest -q                     # offline suite
python -m pytest --cov=gofile_tool --cov-branch --cov-fail-under=100 --cov-report=term-missing
python -m ruff check src tests tools examples typings
python -m ruff format --check src tests tools examples typings
```

The `0.2.4` baseline suite collected `3,095` tests in `318` test modules at checkout `9971cb6` (2026-12-19) in the verified Python 3.13 Linux run (`3,093` passed; `2` skipped because `git-lfs` was unavailable) and requires no token or network; the `v0.2.4` tag itself (`8cfc719`, 2026-12-14) collected `2,612` tests in `292` modules — the two counts come from different checkouts and must not be mixed. The quality gate requires 100% statement and branch coverage of runtime code (`fail_under=100`); measured coverage and test count depend on the checkout and environment. The separate, not-yet-published upgrade working tree ran with 100% statement/branch coverage on Python 3.13; test counts grow per commit, so re-measure with `pytest --collect-only`. Full test runs were also recorded on Python 3.11, 3.12, 3.13, and 3.14. These are checkout-specific local results, not a published-release claim.
Local HTTP fixtures cover crashes, malformed responses, source replacement,
locks, throttling, refresh identity, i18n and error mapping. Live smoke scripts
are opt-in (`tools/smoke/`). The configured CI matrix covers Ubuntu/macOS ×
Python 3.11–3.14. Windows is not in the matrix and is not supported yet ([help wanted · #94](https://github.com/ifprogod/gofile-tool/issues/94)): the runtime
relies on POSIX descriptors (`dir_fd`, `os.pwrite`, `os.fchmod`), so the suite does
not run there. Docker runtime and long endurance runs require separate validation.

## 21. Building and PyPI releases

```bash
python -m pip install build twine
python -m build && python -m twine check --strict dist/*
python tools/quality/check_release_artifacts.py --artifacts dist
```

Ordinary `python -m build` sdists may differ between builds. The release workflow
builds from two independent source archives with the same toolchain and `SOURCE_DATE_EPOCH`, canonicalizes the
sdist with `tools/quality/reproducible_sdist.py`, and compares both artifact sets.
This does not prove reproducibility across different environments or toolchains.
The canonicalizer accepts trusted local build artifacts and never overwrites output.

The release workflow also creates a CycloneDX SBOM for one isolated default
runtime resolution from the wheel. It excludes uninstalled extras/dev packages,
does not replace signed provenance, and the directly pinned SBOM tool version
does not imply hash-pinned transitive tool dependencies.

The standalone PyPI long description is generated from `docs/PYPI_OVERVIEW.md`
(`tools/quality/build_pypi_description.py`, CI-checked). Releases: pick an
unused PEP 440 version, keep tests at 100%, verify clean installs, then publish
a GitHub Release for the `vX.Y.Z` tag. The `Release` workflow
(`.github/workflows/release.yml`) reruns every check, builds, attaches the
wheel, sdist, SBOM, `PROVENANCE.json` and `SHA256SUMS` to the release, and
uploads to PyPI through **Trusted Publishing** (OIDC, no stored token) with
attestation provenance. Trusted Publishing needs a one-time publisher on PyPI
(Manage → Publishing → GitHub: owner `ifprogod`, repository `gofile-tool`,
workflow `release.yml`, environment `pypi`). **PyPI versions are immutable** , 
fixes ship as a new version (e.g. `0.2.0` → `0.2.1`), old releases are yanked,
never reused.

## 22. Troubleshooting

| Symptom | Fix |
|---|---|
| `gft` not found | Activate the right environment; try `python -m gofile_tool --help` |
| `COLLISION` with `--export-token` | Preserve the existing token; choose a new path, or use --force only for a deliberate replacement |
| `Cannot safely open upload source` / `Source symlinks are not allowed` on macOS | `/tmp`, `/var`, `/etc` are system symlinks; a source directly inside a symlinked directory is refused — pass the real path (`/private/tmp/...`) |
| `WEBSITE_TOKEN_UNAVAILABLE` | Install `gofile-tool[browser]` + `playwright install chromium`; `gft doctor` explains |
| `ACCESS_DENIED` | Check token, permissions and content ID; HTTP 401/403 does not prove the ID exists or Premium is the cause |
| `PREMIUM_REQUIRED` | The service clearly reports a tier gate for that operation; do not try to bypass it |
| `AUTH_REQUIRED` | Directory uploads need an owner token, `--folder-id`, `--job-dir` |
| `AUTH_REQUIRED` from `gft repo snapshots`/`check` | Encrypted repositories need `--key-env` for every action (snapshot metadata is encrypted too) |
| `BUSY` | Another process holds the destination lock |
| Job with `inflight` | Reconcile remotely first; never delete the journal to force a replay |
| Vietnamese messages | `--lang vi` or `GFT_LANG=vi` |
| No `gft mcp` | Use `gft-mcp` (Python ≥ 3.11 + `[mcp]`) |

## 23. Documentation and license

Full documentation set (guides, contracts, release notes) lives in `docs/`, 
see the [documentation index](docs/README.md); this English README is the default
document, with the [Vietnamese README](README.vi.md) alongside. The [runtime limits reference](docs/reference/limits.md)
lists every numeric cap and range bound with the module that defines it.

- [Blog: automating Gofile uploads without losing data](docs/blog/automating-gofile-uploads.md) · [Tutorial: CI/CD pipelines and agent uploads with `gft`](docs/tutorials/cicd-and-agent-automation.md)

Licensed under [Apache License 2.0](LICENSE). MIT notices for original code are
preserved in [LICENSES/MIT-original.txt](LICENSES/MIT-original.txt) and
[NOTICE](NOTICE). This project is not an official Gofile client. Participation
is governed by the [Code of Conduct](CODE_OF_CONDUCT.md); security reports go
through the private channel described in [SECURITY.md](SECURITY.md).

## 24. Terminal presentation and performance

A real screen recording of `gft 0.2.6` is at the [top of this README](docs/assets/quickstart.gif), and the live upload bar is [right below](docs/assets/progress-bar.gif). A synthetic Rich rendering of `gft commands` is in the [CLI reference](docs/reference/cli.md).

![Terminal session showing the live upload bar advancing file by file during a real recursive upload](docs/assets/progress-bar.gif)

*The rich upload bar in a real transfer: the Status spinner covers planning, then the bar owns one stable terminal line while eight files upload.*

Auto output uses Rich on a terminal and JSON for redirected stdout. --format plain gives
simple text; --format rich selects styled tables; --json takes precedence for automation.
NO_COLOR and --no-color disable colors. Filenames remain literal text, not Rich markup.

Rich file tables display at most 50 rows by default (`--rows 1..100000`, `--width 40..1000`) and explicitly report omitted rows. This bounds
presentation work, not the transfer selection or JSON result. Use `--json` for the complete
result. The activity spinner does not invent percentage, ETA or throughput.

`--workers 1..1024` parallelizes files, **`--segments 1..128`** parallelizes HTTP `Range` segments of large files (`>=1 MiB`, `os.pwrite`), and **`--upload-workers 1..256`** parallelizes recursive uploads. Streaming uses `1 MiB` buffers.

## 25. Persistent queue and further guides

```bash
gft queue add CONTENT_ID --queue-dir ./jobs-download --out ./downloads --workers 16
gft queue list --queue-dir ./jobs-download
gft queue run JOB_ID --queue-dir ./jobs-download --token-file ./owner.token --auth-mode quickjs
gft queue drain --queue-dir ./jobs-download --jobs 8 --token-file ./owner.token --auth-mode quickjs
```

Replace `JOB_ID` with the returned identifier. Supports up to `1,000,000` jobs per queue, `1..1024` workers per job, and `1..128` parallel jobs via `gft queue drain --jobs`. Jobs bind to an account fingerprint; no token, password or direct URL is persisted.

- [Queue operations and recovery](docs/guides/operations-and-queue.md).
- [Installation/upgrades](docs/guides/installation.vi.md), [SDK](docs/guides/python-sdk.vi.md).
- [Complete parser catalog](docs/reference/cli-options.md), [troubleshooting](docs/guides/troubleshooting.vi.md), [rclone integration](docs/guides/rclone.md).
- [Download guide](docs/guides/downloads.md) (segments, cache, region probe), [policy & guardrails](docs/guides/policy-and-guardrails.md).
- [Release validation](docs/development/releasing.md), [verification scope](docs/development/verification.md).

There is no configured public repository/docs host yet. Source-relative documentation links
are intended for checkout/sdist readers; the PyPI description is standalone. Preserve
ownership tokens and journals during upgrades and inspect uncertain mutations before retrying.

## 26. Presentation and command discovery

[Full workflows](docs/guides/cli-workflows.md) ·
[Generated parser reference](docs/reference/cli-options.md).

```bash
gft commands --group transfer
gft examples dl
gft commands --format rich --theme violet --width 100 --rows 12 --compact
gft profile path
gft pf resolve weekly
```

Discovery lists groups, commands, aliases and examples without creating clients,
credentials or executing examples. Filter with `--group`, `--search`, or a command.
`profile`/`pf`/`config`/`profiles` share actions; path reports location/existence without
reading config, resolve exposes saved command/target/option argv without network or
token resolution. It is not a trace of another invocation's overrides or all SDK defaults.
Protect logs containing configured paths or metadata.

Rich controls: **`--theme cyan|violet|ocean|mono`**, **`--width 40..1000`**,
**`--rows 1..100000`** (default 50), **`--compact`**. Themes are fixed accents;
mono/NO_COLOR/--no-color disable color. Tables cover files, check jobs, preview targets,
profile names and command catalogs; arbitrary data retains JSON presentation.
Names are literal text, never style markup. Rows bound screen work, never selection
or full JSON/plain. Compact replaces the panel, not warnings/errors. `--json` always
wins over format. Check defaults to JSON; profile/catalog auto selects Rich on terminal,
JSON when piped. Styles do not customize help. No fake percentage/ETA is introduced;
local commands and cooperative checks do not use the supervisor spinner.

## 27. Profiles and CLI configuration

Use `gft check` / **`gft ck`**, not the long standalone executable. The legacy
`gft-check-downloads` remains supported, as do previous commands and flags.
`d`/`dl` mean download, `u`/`up` mean upload; `gf` is an executable alias.

- `gft profile init`: create-only editable JSON, POSIX 0600, at
  `~/.config/gofile-tool/profiles.json` (or
  `$XDG_CONFIG_HOME/gofile-tool/profiles.json` when that variable holds an
  absolute path); no overwrite.
- `gft profile list`, `gft profile show weekly`, `gft profile validate`.
- `gft ck -p weekly`: offline check preview; **`gft ck -p weekly -x`** executes.
- `gft dl CODE -p fast`: shared profiles also work with other CLI commands.
- `gft -p weekly`: infer command and target from a profile.
- `gft help ck` / `gft help dl`: focused help. Completion covers new vocabulary.

Example profile file (edit paths for your account; never put a token in JSON):

```json
{
  "version": 1,
  "profiles": {
    "weekly": {
      "command": "check",
      "target": "links.txt",
      "options": {
        "token-file": "/private/owner.token",
        "max-bytes": "10GiB",
        "jobs": 2,
        "workers": 4,
        "deadline": "2h"
      }
    },
    "fast": {
      "command": "download",
      "options": {"workers": 8, "limit-rate": "5MiB/s"}
    }
  }
}
```

Use `--config FILE` with `-p NAME` or profile management to select another file.
Without `-p`, no config is loaded. Precedence: **explicit CLI > profile > defaults**.
Explicit targets replace profile targets; explicit commands must match the profile
command/alias. A CLI `--unlimited` replaces a profile byte budget and vice versa.
Long option names omit `--` in JSON. Values are strings/numbers; boolean true includes
a switch, false omits it. Names allow 1–64 ASCII letters/digits/underscore/hyphen.
Configs are bounded to **16 MiB**, regular non-symlink files, not executable code.
No variable, tilde, include or shell expansion. Relative paths use the invocation's
working directory; use absolute paths with schedulers.

Profiles cannot save execution/deletion/overwrite consent (`execute`, `yes`, `force`),
raw tokens/passwords, `token-stdin`, `export-token`, raw management `value`, sandbox
disabling or credential-bearing proxies. Store token-file references or password
environment variable names instead. Execution still needs `-x` explicitly.
Validation checks schema, flags/types and check preflight, not network permissions
or remote command success. No scheduler, daemon or account is created.

Common additions: `-t` timeout, `-r` retries, `-n` transfer dry-run, `--rate` alias
for `--limit-rate`, `--verify` to override profile hash disabling. Sizes accept
`1MB` (decimal), `1MiB` (binary), and raw whole byte counts. Rates accept `5MiB/s`
and fractional bytes/sec; durations accept `30s`, `5m`, `2h`, `1d`, or raw seconds.

Check-specific controls:
- `-x` execute, `-n`/`--dry-run` offline preview, `-b`/`--budget` byte budget, `-U` unlimited, `-j` links, `-w` files.
  Attached short values such as `-j4`, `-w8`, `-pweekly` also work.
- `--offset N`, `--take N`: slice deduplicated targets; `--reverse` reverses that
  selection, `--forward` restores input order / overrides a reverse profile.
- `--fail-fast`: cooperatively cancel after a target fails; in-flight parallel work
  can finish. Default continues; `--continue-on-error` overrides fail-fast profiles.
- `--report FILE`: create-only private JSON report, also keeps stdout output;
  existing paths/symlinks are rejected before downloading. Use a fresh report name;
  report creation errors can change the exit code to 6.

Example: `gft ck -p weekly -x -j4 --take 20 --budget 2GiB`.
`--json` forces JSON over other formats; check also accepts `--format auto`.
Check help groups execution/budget, selection, storage, network and reports.

## 28. Disposable batch download checks

`gft check`, also available as `python -m gofile_tool.jobs.temp_downloads`,
is a one-shot, scheduler-compatible download/verify/cleanup job. It does not create
accounts, change expiry, run a daemon, or guarantee retention renewal.
The [official FAQ](https://gofile.io/faq) describes free storage as 10 days of inactivity
and says downloads can keep content longer; qualifying byte thresholds and exact reset
timing are not published. A page visit, metadata check or partial download proves no
retention extension. Cold storage, passwords, Premium/API access, custom expiry and
provider traffic policies still apply. Use authorized content only.

Input: UTF-8 text, one code or Gofile sharing URL per line; blank/comment lines are
ignored, duplicates removed, at most `1,000,000` entries. No credentials are needed for
**offline preview**; preview does not inspect metadata or establish link liveness.

```bash
gft ck links.txt

# Sequential links: download -> remove this link's payload -> next link
gft ck links.txt --execute \
  --token-file /private/owner.token --max-bytes 10737418240 --jobs 1 --workers 4

# Explicit unlimited payload budget, bounded parallel links, aggregate rate
gft ck links.txt --execute \
  --token-file /private/owner.token --unlimited --jobs 4 --workers 4 \
  --limit-rate 5242880 --deadline 21600 --min-free-bytes 1073741824
```

Execution requires an existing private `--token-file` (regular non-symlink, POSIX
mode 600) or `GOFILE_TOKEN`, plus either `--max-bytes N` or explicit `--unlimited`.
No implicit guest account creation. `--password-env NAME` reads a shared content
password from the environment. Never paste credentials into chat or command arguments.

- `--jobs`: simultaneous targets, `1..256`, default 1. `--workers`: files per target,
  `1..1024`, default 4; product must be at most `4096`. Unlimited never means unbounded threads.
- `--temp-root`: existing, non-symlink temporary parent; default OS temporary location.
  Each run and each target gets its own private temporary directory. All files for a
  target are removed when that target completes or fails, before the next sequential
  target. Files within a target remain until that target finishes; `--workers 1` does
  not delete each file immediately. Parallel targets retain only their active payloads.
- `--min-free-bytes`: best-effort free-space margin (default 64 MiB), not a hard disk
  quota. Keep sufficient space for active targets and other processes.
- `--limit-rate`: shared payload bytes/second, 0 unlimited. `--deadline`: cooperative
  whole-run deadline, default 7200 seconds. `--timeout`: request timeout, default 30;
  `--retries`: default 2, maximum 100. Pending requests may wait until timeout.
- Existing selection filters: `--include`, `--exclude`, `--min-size`, `--max-size`,
  `--max-files` (default `10,000,000` per target). `--no-verify` disables hashes, not size checks.
  `--refresh-links`, `--auth-mode browser/api`, `--proxy` reuse SDK behavior.
- `--lock-dir`: private persistent lock directory, default
  `~/.cache/gofile-tool/download-checks`. Use the same directory across scheduled
  invocations to reject overlapping runs. Tiny lock sidecars persist, payloads do not.
- `--format json/plain/rich`, `--no-color`: JSON is the default for automation.

**Not an exact on-wire cap:** chunks are counted after HTTP receives them.
`admitted_payload_bytes` is budget-limited; `observed_payload_bytes` can exceed it
by in-flight chunks (up to 1 MiB per worker per read). Retries can count bytes again;
headers, metadata and browser traffic are not counted. The shared rate limiter also
runs after chunk reception. Once the run limit is reached, remaining targets become
`not_started`, not successful. Unlimited still respects deadline, disk and provider rules.

JSON preserves input order and reports `downloaded`, `failed`, `no_files`, or
`not_started`, file counts and error codes, never direct download URLs, credentials,
or raw exceptions. A success needs at least one selected file and no failed files.
`retention_reset: null` intentionally makes no renewal claim. Exit codes: 0 success,
2 invalid input, 3 missing auth, 4 lock busy, 5 partial failure, 6 filesystem error,
130 interruption. Payloads are not backups: they are deliberately removed.
Ctrl+C cooperatively cancels and joins workers before cleanup. SIGKILL, SIGTERM,
power loss or a forced scheduler stop can leave `gft-download-check-*` directories;
inspect and manually remove only your own inactive directories. No automatic stale
folder deletion or unrelated file cleanup occurs.

### Scheduling

Use absolute paths and private credentials/logs, and respect provider policies:

```cron
0 3 * * 1 /opt/gft/venv/bin/gft ck -p weekly -x --config /private/profiles.json >> /private/checks.jsonl 2>> /private/checks.stderr
```

Use the same application lock directory (`--lock-dir`) for every run so overlapping
runs are blocked. Manage log rotation externally and test a small authorized run
first. This does not turn temporary free storage into guaranteed permanent storage.

## 29. Streaming, encrypted archives, sync, dedup, clone and Agent Skill

```bash
# Zero-disk UNIX pipe streaming with SHA-256 + MD5 verification:
tar -czf - ./logs | gft stream-upload --name logs.tar.gz --folder-id FOLDER_ID --upload-region fastest --token-file ./account.token --auth-mode quickjs --json
gft stream-download CONTENT_ID --token-file ./account.token --auth-mode quickjs > ./restored_logs.tar.gz

# Deterministic directory archiving + GFTENC01 AES-256-GCM + SafeTarExtractor:
GFT_KEY='strong-secret' gft archive-upload ./project --folder-id FOLDER_ID --key-env GFT_KEY --token-file ./account.token --auth-mode quickjs --json
GFT_KEY='strong-secret' gft archive-download CONTENT_ID -o ./extracted --key-env GFT_KEY --token-file ./account.token --auth-mode quickjs --json

# Zero-disk _SliceStream chunking, 4-mode sync, remote deduplication & server-side clone:
gft pack-upload ./dataset.bin --chunk-size 64MiB -w 16 --folder-id FOLDER_ID --token-file ./account.token --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored -w 16 --segments 8 --token-file ./account.token --auth-mode quickjs --json
gft sync ./dataset --folder-id FOLDER_ID -w 16 --bidirectional --auth-mode quickjs --token-file ./account.token --json
gft dedup FOLDER_ID --recursive --apply --yes --auth-mode quickjs --token-file ./account.token --json
gft clone SHARE_CODE --destination FOLDER_ID --auth-mode quickjs --token-file ./account.token --json

# Official bundled Agent Skill inspection, validation & installation:
gft skill check --json
gft skill install -o ~/.claude/skills --json
```

## 30. Development history `0.2.3`–`0.2.4`

Version `0.2.3 beta thử nghiệm 1` adds block-deduplicated repositories, erasure coding, local protocol gateways, `AsyncGofile` HTTP/2, and MCP v2 with five core dependencies; the hardening update adds `defusedxml` for XXE/DTD-safe WebDAV XML parsing:

Version `0.2.3 beta thử nghiệm 2` (2026-12-07) is the post-audit hardening release: it resolves 38 audit findings (35 code fixes, 1 documentation fix, 2 probe false positives locked down by regression tests) and 10 follow-up defect groups; snapshot metadata of encrypted repositories is now encrypted, so `snapshots`/`check` need `--key-env`; and `gft git-lfs` is covered by integration tests against the real `git lfs` binary. See the [CHANGELOG](CHANGELOG.md).

Version `0.2.3 beta thử nghiệm 3` (2026-12-07) is the follow-up hardening release: it resolves the fail-safe items left by the second review round (hash cache, `BandwidthLimiter`, MCP client lifecycle, control plane, `jobs/journal/`, `jobs/watcher.py`), adds the `key_env` argument to the `gofile_repo_snapshots` MCP tool, makes `gft-mcp --transport streamable-http` bind an explicit policy (`--host`/`--port`/`--path`, default `127.0.0.1:8000/mcp`), installs `git-lfs` in the CI workflow, and syncs `skills/gofile-tool/` with the bundled skill. See the [CHANGELOG](CHANGELOG.md).
Version `0.2.3 beta thử nghiệm 4` (2026-12-07) is the cross-process hardening release: the control plane rolls a principal back when its audit record cannot be written, `append` terminates a record that lost its newline, and readers ignore a fragment that is still being written; `gft-mcp --transport streamable-http` validates `--host` and the port before starting and enables DNS-rebinding protection for every loopback bind; real multi-process tests cover both. See the [CHANGELOG](CHANGELOG.md).
Version `0.2.3 beta thử nghiệm 5` (2026-12-07) is the repository restructure: no CLI, SDK, or MCP behaviour changes; `164` test modules at that time are grouped by package (`tests/unit/<package>/`), repository contracts (`tests/contract/`), and cross-package regressions (`tests/regression/`, removed in `0.2.3`); `42` files were renamed after their module; `tests/contract/layout/` locks the layout as a test. See the [CHANGELOG](CHANGELOG.md).

Version `0.2.3` (2026-12-13): every runtime module of `400` lines or more is now a package, no test module is `400` lines or longer (`291` modules in `32` groups), large uploads hash on two threads and are not re-hashed after the transfer, the recursive-upload journal checkpoints at most every `0.2 s`, FastCDC chunking is about `1.7x` faster, every public definition of the internal modules has a docstring, and `docs/reference/limits.md` lists every runtime limit; this release adds `gft job-status --summary` and the performance, journal, reliability, and documentation fixes. See the top section of the [CHANGELOG](CHANGELOG.md).

Version `0.2.4` (2026-12-14): the patch for Python builds without hard links (Termux on Android), `gofile_tool` no longer reads `os.link` at import, so `gft tui` and every other command start; every no-clobber publication (download `commit()`, tar extraction, envelope encryption, key files, storage) goes through `link_noreplace` and still never replaces an existing destination. No flag, default, exit code, file format, or public import path changed. See the top section of the [CHANGELOG](CHANGELOG.md).

```bash
# FastCDC content-defined deduplicated snapshots:
gft repo --repo-action init --folder-id FOLDER_ID --token-file ./account.token --json
GFT_KEY='secret' gft repo ./workspace --repo-action backup --folder-id FOLDER_ID --tag v1 --key-env GFT_KEY --token-file ./account.token --json
GFT_KEY='secret' gft repo --repo-action restore --folder-id FOLDER_ID --snapshot-id latest -o ./restored --key-env GFT_KEY --token-file ./account.token --json
# Encrypted repositories: snapshots/check need --key-env too; snapshot metadata is GFTENC-encrypted with the chunks
GFT_KEY='secret' gft repo --repo-action snapshots --folder-id FOLDER_ID --key-env GFT_KEY --token-file ./account.token --json

# GF(2^8) Reed-Solomon parity + 0-byte staging direct unpack:
gft pack-upload ./huge.iso --chunk-size 64MiB --parity-shards 2 -w 16 --folder-id FOLDER_ID --token-file ./account.token --auth-mode quickjs --json
gft pack-inspect CONTENT_ID --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored --direct-unpack -w 16 --token-file ./account.token --auth-mode quickjs --json

# Local HTTP 206 Range / WebDAV / S3 gateways, Git LFS, watch, lifecycle & Rich TUI:
gft serve CONTENT_ID --protocol http --port 8080 --auth-mode quickjs
gft serve FOLDER_ID --protocol webdav --port 8081 --token-file ./account.token
gft serve FOLDER_ID --protocol s3 --bucket artifacts --port 9000 --token-file ./account.token
gft git-lfs FOLDER_ID --lfs-mode config --json
gft watch ./dataset --folder-id FOLDER_ID --hash-cache ./.gft-hashes.sqlite --max-cycles 1 --token-file ./account.token --json
gft lifecycle FOLDER_ID --lifecycle-action audit --token-file ./account.token --json
gft tui --once --token-file ./account.token
```

---

**If this tool saves you time, a GitHub star is the simplest way to help it grow** — one click makes the project much easier to find: **[⭐ Star on GitHub](https://github.com/ifprogod/gofile-tool)**
