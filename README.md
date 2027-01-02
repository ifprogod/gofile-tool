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
[![CI](https://github.com/ifprogod/gofile-tool/actions/workflows/ci.yml/badge.svg)](https://github.com/ifprogod/gofile-tool/actions/workflows/ci.yml)
[![Docker validation](https://github.com/ifprogod/gofile-tool/actions/workflows/docker-validation.yml/badge.svg)](https://github.com/ifprogod/gofile-tool/actions/workflows/docker-validation.yml)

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

For AI agents: `gft-mcp` (MCP server, up to 12 tools) · `gft skill install` (Agent Skill) · every command supports `--json` and stable exit codes (`gft queue` and `gft plugin` print the same v1 envelope, with the queue payload under `data.result` — see `docs/reference/cli.md` §2).

**Latest PyPI release: `0.2.8` (Python ≥3.11 project-wide) · Linux/macOS · Apache-2.0**, [release history](https://pypi.org/project/gofile-tool/#history) · [source](https://github.com/ifprogod/gofile-tool) · [issues](https://github.com/ifprogod/gofile-tool/issues)

---

## Table of contents

1. [Why gofile-tool exists](#1-why-gofile-tool-exists)
2. [Project name and scope](#2-project-name-and-scope)
3. [Features and limits](#3-features-and-limits)
4. [Comparison with other tools](#4-comparison-with-other-tools)
5. [Credits](#5-credits)
6. [Requirements](#6-requirements)
7. [Installation and updates](#7-installation-and-updates)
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
18. [Security and sensitive data](#18-security-and-sensitive-data)
19. [Project layout](#19-project-layout)
20. [Testing and verification](#20-testing-and-verification)
21. [Building and PyPI releases](#21-building-and-pypi-releases)
22. [Troubleshooting](#22-troubleshooting)
23. [Documentation and license](#23-documentation-and-license)
24. [Terminal presentation and performance](#24-terminal-presentation-and-performance)
25. [Download queue: the complete example](#25-download-queue-the-complete-example)
26. [Documentation map and upgrade procedure](#26-documentation-map-and-upgrade-procedure)
27. [Presentation and command discovery](#27-presentation-and-command-discovery)
28. [Profiles and CLI configuration](#28-profiles-and-cli-configuration)
29. [Disposable batch download checks](#29-disposable-batch-download-checks)
30. [Streaming, encrypted archives, sync, dedup, clone and Agent Skill](#30-streaming-encrypted-archives-sync-dedup-clone-and-agent-skill)
31. [Development history 0.2.3–0.2.4](#31-development-history-023024)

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

The journey so far: `0.1.0` (09/2026) → `0.2.0` (11/2026) → `0.2.4` → `0.2.5` (12/2026) → `0.2.6` (12/2026) → `0.2.7` (12/2026) → `0.2.8` (12/2026). Per-release details live in the [CHANGELOG](CHANGELOG.md) and the [development history section](#31-development-history-023024).

## 2. Project name and scope

| Name | Meaning |
|---|---|
| `gofile-tool` | PyPI distribution and full CLI command |
| `gft` / `gf` | Short commands; `gf` is the legacy compatibility alias |
| `gofile_tool` | Python import namespace (`Gofile`, `GofileError`, `TokenPool`) |
| `gft-mcp` | MCP stdio server entrypoint (optional extra `[mcp]`) |
| `gft skill` (`sk`) | Inspect, validate, and install the bundled official Agent Skill |

This is an **unofficial client**, not endorsed or certified by Gofile. It never bypasses
private, password, Premium, frozen, or account limits; every access gate is
**server-authoritative**.

The strings `CONTENT_ID`, `FILE_ID`, `FOLDER_ID`, `ROOT_FOLDER_ID` and `LINK_ID` in the
examples are placeholders; do not run a command with remote side effects before the target is
clear.

## 3. Features and limits

### Technical overview

`gofile-tool` downloads, uploads, backs up via FastCDC deduplication (`gft repo`),
synchronizes both ways, streams over UNIX pipes, packs `GFTENC02`-encrypted archives, serves
HTTP 206 / WebDAV / S3 local gateways (`gft serve`), acts as a Git LFS custom transfer agent
(`gft git-lfs`), deduplicates, clones, and manages Gofile content **you own or are allowed to
access**, returning stable JSON for automation and AI agents. Short command: **`gft`**;
**`gofile-tool`** and **`gf`** run the same implementation. Includes **Python SDK v3**
(`Gofile` & `AsyncGofile`), an operator-scoped **MCP v2 server** (`gft-mcp`, up to 12 tools,
4 resources and 3 prompts over `stdio`, `streamable-http` or legacy `sse`) and a **bundled
official Agent Skill** (`gft skill` / `skills/gofile-tool/SKILL.md`).

> **Integration:** use JSON/JSON Schema for scripts and applications, `gft-mcp` for MCP hosts,
> and `gft skill` for Claude Code / Codex / Cursor / Arena Agent workflows. See
> [testing scope](#20-testing-and-verification) before choosing a deployment platform.

### Main capabilities (`0.2.8`)

| Area | Capability |
|---|---|
| Fast auth & TokenPool | Embedded `QuickJS` sandbox, ~80 ms script evaluation (`--auth-mode quickjs` / `auto`, `64 MiB` RAM cap, zero browser needed), Chromium (`browser`), `api`, and `--token-pool FILE` 429 auto-rotation + pooled `quota` |
| HTTP & Download | Keep-alive `HTTPAdapter(64, 1024)`, size/MD5 checks, `--workers 1..1024`, parallel HTTP `Range` `--segments 1..128` (`os.pwrite`), identity partials, atomic publish |
| File & Tree Upload | `1 MiB` streaming read chunks (`16x` fewer syscalls), `--upload-region fastest` prober, recursive uploads up to the `10,000,000`-file ceiling (~`2 KiB` RAM per planned file) with `--upload-workers 1..256` and multi-core SHA-256/MD5 hashing |
| Journals & Reconcile | Both atomic JSON (`<=512 MiB`) and **O(1) SQLite WAL** (`--journal-backend sqlite`), plus after-incident reconciliation with `gft job-reconcile --apply` (`--resume --reconcile`) |
| Streaming & Archives | `stream-upload` (`su`) / `stream-download` (`sd`) over `stdin`/`stdout` (0 bytes of temp disk); `archive-upload` (`au`) / `archive-download` (`ad`) (`.tar.gz` + `GFTENC01` + `SafeTarExtractor`) |
| Pack & Encryption | Zero-disk `_SliceStream` `pack-upload` (`pu`, `ceil(size / --chunk-size)` parts, no part-count cap) / `pack-download` (`pd`); `encrypt` (`enc`) / `decrypt` (`dec`) `GFTENC01` AES-256-GCM |
| Sync, Dedup & Clone | Incremental `(size, md5)` `sync` (push replaces the superseded remote copy, `--pull` picks the newest duplicate, `--mirror --yes`, `--bidirectional`), `dedup` remote duplicate audit/prune, and zero-bandwidth server-side `clone` |
| Queue & Check | First-class `gft queue` (`1,000,000` jobs, parallel `drain --jobs 1..128`) and `gft check` (`1..256` jobs, `<=4096` combined workers) |
| Management & Quota | `quota` (storage plus the rolling 30-day `ipTraffic`), `account`/`servers`, `register --email` (requests a sign-in link), `mkdir`/`rename`/`set`/`copy`/`move`/`import`/`search`, `direct-link`, `set --attribute expiry --delete-after-expiry`, `clean-locks`, `history` |
| i18n, SDK v3, MCP & Skill | English/Vietnamese messages (`--lang vi`, `GFT_LANG`); Python SDK v3 (`Gofile`, `AsyncGofile` HTTP/2, `with Gofile(...)`, `progress_callback`); `gft-mcp` (up to 12 tools, 4 resources, 3 prompts, `stdio` / `streamable-http` / legacy `sse`; opt-in bearer auth and transfer progress notifications on HTTP transports); `gft skill` |
| Repo, Gateways & Expansion | FastCDC deduplicated repository `gft repo` (`init`/`backup`/`snapshots`/`restore`/`check`), local gateway `gft serve` (HTTP 206 / WebDAV / S3), `gft git-lfs`, `gft watch`, `gft lifecycle`, `gft tui`, `GFTENC02`/`GFTENC03`, Ed25519 signatures, `backup-run`/`schedule`/`schedule-recipe`/`daemon`/`plugin-list`/`controlplane-user-add`/`audit-verify`/`webui` (read-only journal dashboard) |
| Policy & Guardrails | Declarative `gft.policy.toml` applied before every command: `deny`, `max_bytes_per_run` (upload/transfer/pack/archive share one budget), `require_dry_run_first`, `allow_overwrite=false`; unknown keys fail closed; `POLICY_DENIED` exit `3`; `GFT_POLICY_BYPASS=1` is audit-logged |

### Published limits

- MCP runs over local `stdio`, `streamable-http` or legacy `sse` (loopback by default, with
  DNS-rebinding protection and opt-in bearer auth) and exposes read tools, bounded downloads
  and `gofile_upload` into an operator-named folder only — there is **no** delete or publish
  tool over MCP.
- `gft daemon run` executes an operator-supplied schedule loop but never auto-starts or manages
  a service: `sync`, `queue drain` and `check` still run explicitly, from cron/systemd, or
  through `gft daemon`.
- `/contents/restore` and `/contents/recycle` still answer HTTP 404/400 against the live Gofile
  service and stay pinned as experimental by response-shape contract tests.
- No blind replay of write operations (`inflight`) before reconciliation through
  `job-reconcile`.
- Platform validation is listed in [section 20](#20-testing-and-verification).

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
- Recommended: `gofile-tool[quickjs,crypto]` for embedded website-token generation without a 300 MB Chromium download (QuickJS script evaluation ~80 ms, first call ~210 ms including the script download) and `GFTENC01` AES-256-GCM encryption.
- Optional `--auth-mode browser` requires extra `[browser]`, Playwright Chromium, and the matching OS libraries.
- Read access to upload sources; write access to output/job directories; on POSIX the download directory must be owned by you and **not group/world writable**; runtime lockfiles stay isolated in `/tmp/gft-locks-{uid}`.
- Network for remote operations; `doctor --local`, `upload --dry-run`, `job-status`, `history`, `clean-locks`, `verify`, `encrypt`/`decrypt`, `skill`, `commands`, `examples`, `schema`, `completion` are **offline**.

`--auth-mode api` skips the signing provider but is **not** a way around access limits: the
endpoint and account still need the matching rights or service tier.

## 7. Installation and updates

### 7.1. From PyPI (recommended)

```bash
# Recommended install (QuickJS + AES-256-GCM Crypto + MCP):
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version

# Optional Chromium install if you use --auth-mode browser:
python -m pip install --upgrade 'gofile-tool[browser,quickjs,crypto,mcp]'
python -m playwright install chromium
```

On Linux, if you use Chromium and system libraries are missing:

```bash
python -m playwright install-deps chromium
```

Alternative installers:

```bash
pipx install 'gofile-tool[quickjs,crypto,mcp]'   # isolated CLI environment
brew tap ifprogod/gofile-tool && brew install gofile-tool   # Homebrew (macOS/Linux)
```

New here? Follow the [5-minute quickstart](https://ifprogod.github.io/gofile-tool/guides/quickstart/) — install, upload 1 file, download it back — or keep the [one-page cheat sheet](https://ifprogod.github.io/gofile-tool/guides/cheatsheet/) of the 10 everyday commands at hand.

### 7.2. From a local wheel

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install 'gofile_tool-0.2.8-py3-none-any.whl[quickjs,crypto]'
gft --help
```

### 7.3. For development

```bash
cd gofile-tool
python -m pip install -e '.[quickjs,crypto,browser,dev,mcp]'
python -m pytest -q
```

After moving the checkout, reinstall the editable package: the generated `.pth` file and
entry-point shebangs can still point at the old path.

## 8. Quick start

![Terminal session running gft 0.2.6: a real upload to gofile.io, a verified download, and structured JSON output](docs/assets/quickstart.gif)

```bash
# Metadata for content you are allowed to access
gft info CONTENT_ID --json

# Download with MD5 verification
gft dl CONTENT_ID -o ./downloads --workers 4 --json

# Content tree and link list
gft tree CONTENT_ID --json
gft links CONTENT_ID --json

# Local upload plan — no byte leaves the machine
gft upload ./photos --recursive --dry-run --include '*.jpg' --json

# Configuration diagnostics (reports a missing browser instead of failing)
gft doctor --json
```

Aliases: `i`/`ls` → `info`, `dl` → `download`, `up` → `upload`, `rm` → `delete`.

Every command has its own help page: `gft help upload`, `gft upload --help`, `gft help mkdir`.
A page shows the syntax, the command's own options and a pasteable example; `gft --help` still
shows the grouped overview.

## 9. Tokens, ownership, passwords, proxy

### Owner token

There is no raw token argument on the command line. Use `GOFILE_TOKEN` from a secret manager,
a private `--token-file`, or `--token-stdin` (one private line on stdin; the supervised worker
receives the secret in its stdin JSON request, never in argv or its environment). Never write a
token into source, logs or an issue. `account`, management mutations and directory uploads need
an **owner token**; a token does not imply ownership of every folder — the server decides the
effective rights.

### Creating a guest, requesting a sign-in link, or logging in with an API token

```bash
# Create a new guest and save its account token; keep this file for later runs.
gft guest --export-token ./guest.token --json

# Ask Gofile for a standard account and a sign-in link delivered by email.
# The command takes no token and exports none; the sign-in completes on Gofile's side.
gft register --email you@example.com --json

# Real account: sign in on the Gofile website, copy the account/API token from the profile,
# then run this and paste the token at the hidden prompt:
gft login --export-token ./account.token --json

# Reuse the token file for later transfers and management
gft account --token-file ./account.token --json
gft upload ./document.pdf --token-file ./guest.token --json
gft download CONTENT_ID --token-file ./account.token -o ./downloads --json
```

`login` validates the token with the API before saving it; it collects no password or email, is
not OAuth and issues no API key of its own. `guest` deliberately creates a new account: it
ignores an existing `GOFILE_TOKEN` so it cannot write over the wrong one, and it rejects token
files. The CLI no longer accepts a raw token on the command line; use `--token-file`,
`GOFILE_TOKEN`, or `--token-stdin`, for example
`gft info CONTENT_ID --token-stdin < ./private-token.txt`. Without an interactive terminal,
`login` uses `GOFILE_TOKEN` from a secret manager or `--token-file FILE` instead of prompting.
If `GOFILE_TOKEN` is already set, `login` uses that value and shows no prompt; unset it to paste
a different token. Token input must be a regular file — no final symlink — and must not be
readable by group or others (`chmod 600 FILE`). `--token-file` wins over `GOFILE_TOKEN`.
`--token-stdin` cannot be combined with `--token-file`, `--token-pool`, `--token-keyring` or
`GOFILE_TOKEN`, and accepts only one private ASCII line.

A token file is an all-powerful password: never send it to chat, logs or Git. Use `--force` only
when you really mean to replace the destination file; a failed login never replaces the old one.
Premium ceilings, permissions and rate limits remain Gofile's decision.

### Guest single-file upload

```bash
gft upload ./document.pdf --export-token ./guest.token --json
```

- A guest upload **requires** `--export-token FILE` so the management credential of the uploaded
  file survives (the file is create-only, mode 0600 on POSIX).
- Re-running the same command while the token file exists returns `COLLISION` with guidance:
  remove the file, pick another path, or add **`--force`** to overwrite deliberately.
- The credential is written **early**, as soon as the account exists — not only when the command
  ends.
- With `--force`, the new token is written to a staging file in the same directory and then
  atomically replaces the destination; initialization failures keep the old file, and a symlink
  destination is rejected. If the process is killed mid-way, `.gft-token-*` staging files can
  still hold sensitive data; only the owner should inspect and remove their own. Power-loss
  durability is not guaranteed.
- `upload --dry-run` never creates the token file (the envelope carries a warning).
- Directory uploads (`--recursive`) need an owner token; they never create a guest.

### Content password

```bash
gft info CONTENT_ID --password-env GOFILE_FOLDER_PASSWORD --json
# One server page per response; listing options do not apply to download/tree
gft info CONTENT_ID --page 1 --page-size 100 --sort-field name --sort-direction 1 --content-filter photo --json
```

Pass the **variable name**, never a literal password. This is the service's metadata-protocol
hash, not client-side encryption.

### Proxy

`--proxy`/`GOFILE_PROXY` with an explicit HTTP/HTTPS/SOCKS5/SOCKS5H scheme, host and port. An
explicit proxy is **exclusive** — there is no silent fallback. Without an explicit proxy,
Requests may still use the system environment configuration.

If your organization runs an authorized HTTPS reverse proxy that receives the full Gofile URL
after a prefix, set `GOFILE_PROXY_PREFIX` (or pass `proxy_prefix=` to the SDK). It is an explicit
route, not a fallback. The reverse proxy sees the bearer token and the request metadata, so only
configure an endpoint you trust. Proxy configuration changes neither access rights nor Gofile's
traffic and storage decisions. `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE` add a private PEM CA bundle
while keeping TLS verification on; the `browser` website-token mode does not support a private CA
bundle, so use `quickjs`/`api` or drop that setting.

### Network diagnostics inside an agent or container

* `curl -I --connect-timeout 10 https://gofile.io/` and the same for `https://api.gofile.io/`.
  HTTP 200 only proves the origin endpoint answers, not that a specific object may be downloaded.
  Try `gft doctor --json` and `gft info URL --auth-mode browser --json`.
* `NETWORK_ERROR` is an API connection failure; it does not by itself prove a blocked IP. Compare
  DNS, connect/timeout, TLS and another network; if needed, use a proxy you control through
  `GOFILE_PROXY` or `--proxy` (see above). Browser and HTTP both need to reach that proxy; there
  is no direct fallback. Never publish proxy credentials or tokens in a log.
* `WEBSITE_TOKEN_UNAVAILABLE`: install the browser and Linux libraries from section 7, then check
  the sandbox. Default Docker seccomp can block user namespaces; see the opt-in profile and the
  syscall-widening warning in `docker/README.md`. Do not disable the Chromium sandbox or run
  `--privileged` just to force it through.
* `ACCESS_DENIED` can mean a wrong content code or insufficient rights; HTTP 401/403 does not
  confirm that the content ID exists or that Premium is the reason. Check the token, the rights
  and the content code, then respect the service decision. `PREMIUM_REQUIRED` appears only when
  the service names a tier limit; do not try to defeat it with a browser.
* `RATE_LIMIT`: wait and retry, respect `Retry-After`, avoid creating guests in a loop. A guest
  token can be kept with `--export-token` (sensitive file, 0600) and reused through
  `GOFILE_TOKEN` from a secret manager. Never paste a token into an issue, a public terminal log
  or process arguments.

#### Checking and handling a blocked network path

```bash
# No account, no token, no retry, no redirect following.
gft doctor --network-only --json --timeout 10
# Optional automation switch: exit 4 when any endpoint returned no HTTP response.
gft doctor --network-only --network-strict --json --timeout 10
```

The command sends `HEAD` to the three fixed hosts `gofile.io`, `api.gofile.io` and
`upload.gofile.io` through the same proxy policy as the HTTP transport. `--network-strict` checks
connectivity only; 403 or 429 is still an HTTP response and does not fail strict mode. The report
stays in the JSON envelope when a probe errors. `reachable: true` only means an HTTP response
arrived (403/429 included) and does not prove that content can be downloaded; `ok: true` in the
envelope only means the diagnostic command ran. The actual store, the browser, browser-side DNS
resolution and file permissions still need `gft info`/`gft download`. Without an explicit proxy,
Requests may pick up environment proxy settings, but the browser need not use the same proxy: set
`GOFILE_PROXY` explicitly for browser runs.

1. **Firewall/DNS**: ask an administrator for outbound TCP 443 and DNS to `gofile.io`,
   `api.gofile.io`, `upload.gofile.io` and the Gofile stores the transfer needs, including
   `store-*.gofile.io` and `storeN.gofile.io`. Hosts and IPs change; read the current service
   configuration instead of hard-coding an IP. On dual-stack networks, compare IPv4 and IPv6
   resolution and connectivity separately before concluding anything.
2. **An allowed proxy you manage**: configure a proxy with enough rights to reach those hosts.
   Keep credentials in the environment, not in argv:

   ```bash
   # Read the value from a secret manager; this example proxy needs no password.
   export GOFILE_PROXY='http://proxy.internal:3128'
   gft doctor --network-only --json
   gft info 'https://gofile.io/d/CODE' --auth-mode browser --json
   gft download 'https://gofile.io/d/CODE' -o downloads --auth-mode browser --json
   ```

   `GOFILE_PROXY`/`--proxy` is exclusive: API, downloads and the browser use the proxy, with no
   direct fallback. Returning to the default route means removing the configuration deliberately.
   Browser support for proxy types and authentication depends on Chromium/Playwright; test the
   browser, do not infer it from `HEAD`. `HTTP_PROXY`/`HTTPS_PROXY` do not guarantee that the
   browser uses the same route as Requests.
3. **An SSH SOCKS5 tunnel to your own machine** (only where network policy allows it):

   ```bash
   # Run in a separate terminal/process; needs an approved bastion and SSH key.
   ssh -N -D 127.0.0.1:1080 your-approved-bastion
   # In the SAME container/network namespace as the SSH client:
   export GOFILE_PROXY='socks5h://127.0.0.1:1080'
   gft doctor --network-only --json
   gft info 'https://gofile.io/d/CODE' --auth-mode browser --json
   ```

   `socks5h` resolves names through the proxy for Requests; the browser uses the matching
   `socks5`. This SOCKS endpoint has no authentication: bind loopback only, do not expose it, stop
   the tunnel when idle, and confirm the bastion may reach Gofile. If the firewall blocks the
   proxy or bastion, the policy has to change or the job has to run in an allowed environment; no
   client option can fix a firewall.
4. **Corporate TLS/proxy**: on a TLS error, ask the administrator about the trust store/CA,
   HTTPS `CONNECT` and the TLS-inspection policy for both Python and Chromium. Never disable TLS
   verification. With a broken proxy, check host, port, auth, DNS and the proxy ACL; do not use an
   untrusted public proxy, because it sees the connection metadata and may capture credentials
   through unsafe configuration.

On HTTP 429 `RATE_LIMIT`, lower the rate and concurrency, reuse the guest token, respect
`Retry-After` and retry later. Do not switch proxies or IPs to dodge a Gofile quota or block; if
the block persists, contact Gofile or use an account and rights that fit the workload.

## 10. Downloads, filters, batch

```bash
gft download CONTENT_ID -o ./downloads --workers 16 --segments 8 --auth-mode quickjs --json

# Filters
gft dl CONTENT_ID -o ./downloads \
  --include '*.jpg' --exclude '*thumbnail*' \
  --min-size 1024 --max-size 10485760 --max-files 500 --json
```

| Flag | Meaning |
|---|---|
| `--workers` / `-w` | Concurrent files (`1..1024`, default `4`) |
| `--segments` | Parallel HTTP `Range` segments per large file (`1..128`, at least `1 MiB` per segment, written with `os.pwrite`) |
| `--resume-segments` | Persist the `.part.gftseg` bitmap so an interrupted multi-segment download continues where it stopped |
| `--adaptive-schedule` | Shrinks segment concurrency when throughput collapses; a failed or overdue segment is requeued once at the end of the queue |
| `--region-probe` | Probes the candidate store hosts over HTTPS at the start and downloads from the lowest-latency one (host rewrite only, no mid-transfer failover) |
| `--use-cache` / `--cache-size` | Reuses verified blobs from the content-addressed cache (`~/.cache/gofile-tool/blobs`, default LRU ceiling `5G`, env `GFT_CACHE_MAX_BYTES`) |
| `--adaptive-rate` | AIMD congestion-aware worker/request pacing instead of a hard rate ceiling |
| `--include` / `--exclude` | One case-sensitive glob per flag over POSIX relative paths (`fnmatchcase`) |
| `--min-size` / `--max-size` | Minimum/maximum size (bytes or a `MiB`/`GiB` unit) |
| `--max-files` | Cap on selected files (default `10,000,000`; going over is a clear error) |
| `--no-verify` | Downgrades verification to size-only — an accepted risk, chosen explicitly |
| `--refresh-links` | Refreshes a link that answered 401/403 at most once per file, with identity checks |
| `--dry-run` | Still calls metadata (which may need auth) but downloads no content |

The tool reserves destination paths (including the `a.part`/`a` collision), locks the
destination, handles partial/Range data, verifies size plus MD5 when the server provides it, and
publishes atomically. A destination that holds different content is **never overwritten
silently** (`COLLISION`).

### Batch (`1,000,000` targets, `stdin` supported)

```bash
gft batch ./targets.txt -o ./downloads --workers 8 --auth-mode quickjs --json
cat ./targets.txt | gft batch - -o ./downloads --workers 8 --auth-mode quickjs --json
```

`targets.txt` is UTF-8 (or `-` to read `stdin`): one URL/code per line, `#` starts a comment.
Limits: **`1,000,000` targets** and **`8,192` characters per line**. Each target gets its own
output directory; failed jobs appear in `data.jobs`.

## 11. File and directory uploads

### A single file

```bash
gft upload ./document.pdf --folder-id FOLDER_ID --upload-region fastest --auth-mode quickjs --token-file ./account.token --json
gft upload ./photo.jpg --public --export-token ./guest.token --json
```

The source is opened under guard (regular file, no-follow), streamed in **`1 MiB`** chunks, and
identity/hash are checked before and after. `--upload-region fastest` probes latency in parallel
and picks the fastest upload endpoint.

### A directory plan (offline, up to `10,000,000` files)

```bash
gft up ./photos --recursive --dry-run --include '*.jpg' --max-files 500000 --json
```

The plan reports files, paths, sizes, source identity, the folder list and total bytes. Scanning
covers up to **`10,000,000` entries** and depth **`1024`**; symlinks and special files are
rejected.

### A real directory upload (durable job, `1..256` parallel workers, SQLite WAL)

```bash
gft up ./photos --recursive --folder-id FOLDER_ID \
  --job-dir ./transfer-jobs/photos --journal-backend sqlite \
  --upload-workers 32 --auth-mode quickjs --token-file ./account.token --json
```

1. An owner token is mandatory (`--token-file` or `--token-pool`), and `--folder-id` is
   **required** with `--recursive`.
2. `--job-dir` must live **outside the source**; a job supports up to **`10,000,000` files** with
   `--journal-backend sqlite` (O(1) WAL) or `json` (`<=512 MiB`).
3. Every file is hashed with SHA-256 + MD5 on all cores before the first mutation; uploads run in
   parallel with `--upload-workers 1..256`.

## 12. Journal, resume, dedup

```bash
gft job-status --job-dir ./transfer-jobs/photos --json
gft job-status --job-dir ./transfer-jobs/photos --summary --json
gft job-reconcile --job-dir ./transfer-jobs/photos --apply --auth-mode quickjs --token-file ./account.token --json
gft up ./photos --recursive --folder-id FOLDER_ID \
  --job-dir ./transfer-jobs/photos --journal-backend sqlite --resume --reconcile --json
```

`job-status` returns the whole decoded snapshot; `--summary` returns only folder count, file
count, files per state and `inflight`, so a million-file SQLite journal stays inspectable without
reading a single file row.

Journal: `JOB_DIR/state.part.json` or `JOB_DIR/state.sqlite3` (never a token or password). When
the process dies inside a POST window (`inflight`), `gft job-reconcile --apply` (or
`--resume --reconcile`) scans up to `1,000,000` remote metadata pages to reconcile `(name, size,
md5)` exactly before continuing, without re-sending a file. **`gft dedup FOLDER_ID --recursive
[--apply --yes]`** audits and prunes duplicates across a folder you own. Pack uploads keep a
per-source resume journal: re-running the same `pack-upload` re-verifies every recorded part and
uploads only what is missing or changed; `--no-resume` forces a full re-upload.

## 13. Bandwidth, retries, timeouts, cancellation

| Flag | Default | Scope (`0.2.8`) |
|---|---:|---|
| `--timeout` / `-t` | 30 | Per HTTP call |
| `--limit-rate` / `--rate` | 0 | Shared bytes/second per client (for example `20MiB/s`); 0 = unlimited |
| `--deadline` | 7200 s for transfers, 300 s otherwise | Hard CLI watchdog; SDK default remains 300 s |
| `--retries` / `-r` | 2 | **`0..100`**; GETs + automatic `--token-pool` rotation on HTTP `429` |
| `--workers` / `-w` | 4 | Download / sync / pack workers, **`1..1024`** |
| `--segments` | 1 | Parallel HTTP `Range` segments per file, **`1..128`** |
| `--upload-workers` | 1 | Parallel recursive upload workers, **`1..256`** |

## 14. Management commands

Owner scope required (except `servers`); Premium/feature gates are **server-authoritative**. Use
`--value` **or** `--value-file`.

Gofile's public API documentation marks `copy`, `move`, `import` and `search` as Premium-gated;
the server decides the rights at call time, and `error-notPremium` does not prove whether the
content exists. `public --private` resets the public attribute of content; the final read access
still belongs to Gofile, especially when the content sits inside a public parent folder. This
audit run does not execute live mutations to confirm access behaviour.

| Command | Example |
|---|---|
| `quota` | `gft quota --token-file ./account.token --auth-mode quickjs --json` (or `--token-pool`) |
| `account` / `servers` | `gft account --token-file ./account.token --json` |
| `mkdir` / `rename` / `set` | `gft mkdir ROOT_FOLDER_ID --value '"Photos"' --json` |
| `copy` / `clone` / `move` | `gft clone SHARE_CODE --destination FOLDER_ID --json` |
| `dedup` (`dd`) | `gft dedup FOLDER_ID --recursive --apply --yes --json` |
| `import` / `search` | `gft search FOLDER_ID --query photo --json` |
| `public` / `delete` (`rm`) | `gft delete FILE_ID --yes --json` |
| `direct-link` / `update-link` / `delete-link` | `gft direct-link CONTENT_ID --value '{}' --json` |
| `reset-token` | `gft reset-token --token-file ./account.token --yes` (revokes the current token immediately; no replacement is issued) |
| `clean-locks` | `gft clean-locks ./downloads --json` |
| `history` | `gft history ./big.iso --root ~/.local/state/gofile-tool --json` (read-only join over every job journal) |
| `restore` / `empty-recycle` | Experimental endpoints (carry compatibility warnings) |

Management results omit `auth` fields (which can hold `user:password`) and the other known
credential fields. `directLink` URLs are still returned for use; treat them as sensitive and keep
them out of public logs.

Supported attributes: `name`, `public`, `password`, `expiry`, `tags`, `description`, `modTime`;
the accepted value and the effective rights come from the API. Destructive operations (`delete`,
`empty-recycle`, `delete-link`) all require `--yes`.

Utility commands: `verify FILE --sha256 HASH`, `schema`, `completion bash|zsh|fish` (the script
comes back in the response — review it before use). `schema` is the **CLI envelope** schema, not
the MCP tool schema.

## 15. JSON, exit codes, language (i18n), agents

CLI commands default to auto: Rich on a terminal, JSON when redirected. `check` defaults to JSON
in both cases. Use `--json` for automation; `--format auto|json|plain|rich` and `--no-color` are
supported.

```json
{
  "schema_version": "1",
  "ok": true,
  "command": "upload",
  "data": { "planned": true, "operation": "upload", "files": [], "total": 0, "total_bytes": 0, "failed": 0 },
  "error": null,
  "warnings": []
}
```

Authoritative schema: `src/gofile_tool/schema.json` (shipped in the wheel; see
`gft schema --json`). `info` keeps the service envelope, so metadata is under `data.data`;
downloads are under `data.files`; batch results are under `data.jobs`. Always check **the exit
code and `ok`**.

| Exit | Meaning |
|---:|---|
| 0 | Success |
| 2 | Invalid input/path, `COLLISION`, `UNSAFE_PATH` |
| 3 | Auth/access, not-found, password, expiry/frozen/Premium |
| 4 | Network, rate limit, deadline, busy |
| 5 | Partial or integrity failure |
| 6 | Schema/internal/filesystem/provider/worker |
| 130 | Cancelled (Ctrl+C) |

### Message language (i18n), `--lang vi|en`

Error messages and warnings can be **English or Vietnamese**; **error codes** (`COLLISION`,
`PREMIUM_REQUIRED`, ...), exit codes and data fields are **never translated**.

```bash
gft dl CONTENT_ID -o ./downloads --lang vi --json
GFT_LANG=vi gft up ./document.pdf --export-token guest.token --json
```

- Priority: `--lang` > `GFT_LANG` > default `en`.
- Python SDK: `from gofile_tool import i18n; i18n.set_language("vi")`.
- `error.message` and `warnings` are translated; `error.code`, `http_status` and `api_status` are
  not. Because a server status can carry sensitive data, `api_status` keeps only the fixed labels
  the client knows: `ok`, `error-rateLimit`, `error-notPremium`, `error-token`,
  `error-wrongToken`, `error-accountId`, `error-notFound`, `error-notOwner`, `error-owner`,
  `error-limits`. Owner/quota errors are classified as `ACCESS_DENIED` and never retried, even on
  HTTP 200. Any other status is not echoed: `api_status` is `null` and the message says the status
  is unrecognized. This is a compatibility-affecting change for consumers that relied on unknown
  raw statuses; HTTP-based error classification is unchanged.

### Agents

Call the subprocess with an outer timeout and parse JSON (see `examples/cli_download.py`). Do not
parse terminal tables and never put a secret into a prompt or a log. **This is CLI integration,
not MCP** (see section 17).

The frontend commands `check`, `profile`, `commands` and `examples` do not accept `--lang`; column
labels do not change with the message-language selection.

## 16. Python SDK

The package ships a PEP 561 marker so type checkers see the annotations. SDK v3 (`0.2.8`)
supports the `with Gofile(...) as client:` context manager, `TokenPool`, `progress_callback` and
the full sync/streaming/encryption/dedup/clone method set (older documents and
`examples/sdk_v2_workflows.py` call the same API "SDK v2"):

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
    limit_rate=20 * 1024 * 1024,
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

A large upload job with SQLite WAL and automatic reconciliation:

```python
import threading
from gofile_tool import Gofile

cancel = threading.Event()
with Gofile(auth_mode="quickjs", deadline=3600, cancel_event=cancel) as client:
    result = client.upload_tree(
        source="photos",
        destination="FOLDER_ID",
        job_dir="transfer-jobs/photos",
        journal_backend="sqlite",
        workers=32,
        resume=True,
        reconcile=True,
        include="*.jpg",
    )
```

## 17. MCP stdio server

A **real MCP server** over the MCP Python SDK 2.4.x, entrypoint **`gft-mcp`** (Python ≥ 3.11,
extra `[mcp]`). `gft-mcp` supports `--auth-mode quickjs` (zero browser needed), the `stdio`
(default), `streamable-http` or legacy `sse` transport (HTTP transports accept opt-in bearer auth
and can report transfer progress), and up to **12 explicitly gated tools**, four resources (one of
them the content-preview template) and three prompts:

```bash
python -m pip install 'gofile-tool[mcp,quickjs]'
gft-mcp --read-root /ABS/gofile-mcp/read
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --auth-mode quickjs
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --allow-tree --allow-account \
  --download-root /ABS/gofile-mcp/downloads --allow-upload --upload-folder-id FOLDER_ID \
  --auth-mode quickjs --download-workers 8 --download-segments 4
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --allow-pack --allow-repo --allow-resources \
  --transport streamable-http --host 127.0.0.1 --port 8000 --path /mcp --auth-mode quickjs
```

| Tool | Gate | Scope (`0.2.8`) |
|---|---|---|
| `gofile_plan_upload` | Always on | Local metadata plan up to `10,000,000` files, no network |
| `gofile_job_status` | Always on | JSON/SQLite journal or queue summary (`directory` or `job_dir`) |
| `gofile_info` | `--allow-network` + `GOFILE_TOKEN` | Paginated metadata (`page`, `page_size`) with secrets scrubbed |
| `gofile_tree` | `+ --allow-tree` | Recursive file listing with `include`/`exclude` filters |
| `gofile_quota` | `+ --allow-account` | Storage plus rolling 30-day `ipTraffic` (read-only) |
| `gofile_dedup` | `+ --allow-account` | Read-only `(size, md5)` duplicate audit (`apply=False`) |
| `gofile_pack_inspect` | `+ --allow-pack` | Reads a `.gftpack.json` manifest, Merkle digest and Reed-Solomon healability (read-only) |
| `gofile_repo_snapshots` | `+ --allow-repo` | Lists snapshots of a FastCDC repository; an encrypted repository needs `key_env` |
| `gofile_download` | `+ --download-root` | Non-overwriting download, `1..1024` workers and `1..128` segments |
| `gofile_upload` | `+ --allow-upload --upload-folder-id` | Uploads one file from `read_root` into that fixed folder (`public=False`) |
| resource `gofile://content/{code}` | `+ --allow-resources` | Metadata preview or up to `64 KiB` of UTF-8 content (read-only) |

Every flag is fixed at startup by the operator and is never model-controlled. `--scope` restricts
the server to the granted scopes; results are bounded by `--max-result-bytes` (`RESULT_TOO_LARGE`)
and `--max-concurrent` (`BUSY`). A loopback HTTP bind validates `Host` (`421`) and `Origin`
(`403`). `tools/list` publishes `GofileToolMCPResultV1` for the `ok/data` or `ok/error` envelope;
read-only tools carry advisory `readOnlyHint`/`idempotentHint` annotations, never access grants.
The `data` payload stays tool-specific.

Details: [MCP guide](docs/guides/mcp.md). Use `gft-mcp` (with the hyphen) — there is no `gft mcp`
command.

## 18. Security and sensitive data

- Operate only on permitted data; never bypass entitlement, password or private gates.
- Keep tokens/passwords out of source, easily exposed argv, logs, issues and published packages.
- Links, filenames, remote IDs and journals can be sensitive too.
- Directory-descriptor anchoring and no-follow on POSIX; Windows is not supported yet and has no
  equivalent protection.
- MD5 is only a provider-compatibility check, not authenticity and not collision resistance. For
  trustworthy verification, compare a SHA-256 obtained from an independent source with
  `gft verify FILE --sha256 HASH`. SHA-256 also backs local hashing and roundtrip checks.
- Advisory locks do not stop a same-privilege process from misbehaving. On POSIX, runtime locks
  live in `{tempdir}/gft-locks-{uid}` (`0700`), so destination directories hold no `.gft-lock-*`
  files; `gft clean-locks [DIRECTORY]` removes only unheld locks and reports the still-busy count
  in `busy`.
- Chromium sandbox stays enabled by default; `--browser-no-sandbox` is a dangerous opt-in for
  isolated containers only.
- Docker's default seccomp may block the required browser user namespaces; see `docker/README.md`
  for a reviewed opt-in profile and its security trade-offs.
- Never set `ok=true` for a mutation just because the request was sent before the connection
  dropped.

Read [SECURITY.md](SECURITY.md) before running unattended with important data.

## 19. Project layout

`src/gofile_tool/` holds `280` runtime modules in `45` packages:

```text
gofile-tool/
├── README.md · README.vi.md     # primary documentation (EN default, VI in parallel)
├── pyproject.toml               # metadata, deps, extras [quickjs,crypto,browser,mcp,http2,zstd,keyring,all,dev,release], entrypoints
├── skills/gofile-tool/          # bundled official Agent Skill (SKILL.md + references + scripts)
├── src/gofile_tool/             # 280 runtime modules across 45 packages
│   ├── api/                     # transport/ (HTTPAdapter pool), contents/, management, quota, dedup/clone, network_probe
│   ├── authentication/          # QuickJS (~80 ms script eval), Chromium browser, TokenPool (429 rotation), token_file, keyring_store
│   ├── transfers/               # upload/download, download_worker/, upload_tree/, sync/, archive/ (SafeTarExtractor), pack/, repo/, crypto/ (GFTENC01/02), envelope/ (GFTENC03)
│   ├── filesystem/              # path policy, guarded source/store, zero-litter {tempdir}/gft-locks-{uid}
│   ├── jobs/                    # journal/ (JSON + SQLite WAL), reconcile, download_queue/, temp_downloads/, backup_spec/, scheduler, watcher, lifecycle, webhooks
│   ├── gateways/ · storage/     # gft serve (HTTP 206 / WebDAV / S3) · storage backends for backup jobs
│   ├── cli/                     # parser/, engine/, supervisor/, extended_commands/, command_handlers/, command_help/, profiles, skill_cli
│   ├── skill/                   # Agent Skill packaged into the wheel/sdist for `gft skill`
│   ├── integrations/            # git_lfs.py · mcp/ (launcher, policy, scopes, server/ — 12 tools + resources)
│   ├── client/ · core.py        # public SDK v3 facade · compatibility exports
│   ├── i18n/                    # VI/EN message catalogues
│   ├── controlplane/ · plugins/ · observability/ · webui/
│   ├── async_client.py          # AsyncGofile over HTTP/2
│   ├── errors.py                # structured errors + exit codes
│   └── schema.json              # JSON Schema v1 of the CLI envelope
├── tests/                       # 346 modules: unit (277) · contract (34) · security (21) · integration (14) + fixtures/support
├── tools/                       # dev.py, quality/ (docs, package, provenance, benchmark), smoke/ (live, opt-in)
├── typings/                     # stubs for requests-toolbelt
├── docs/                        # reference · guides · development · PYPI_OVERVIEW/DESCRIPTION
└── examples/                    # cli_download.py · python_client.py · sdk_v2_workflows.py
```

Conventions: `snake_case` for modules and functions, `PascalCase` for classes, names that state
the responsibility; scripts use `run_` (orchestration), `validate_` (smoke) and `check_` (guard)
prefixes. Comments explain the contract or invariant instead of restating the line.

## 20. Testing and verification

Contributors can run the whole quality gate with `python tools/dev.py check`; see the
[developer workflow](docs/development/workflow.md) for setup and individual tasks.

```bash
python -m pip install -e '.[dev,all]'
python -m pytest -q                                          # offline suite
python -m pytest --cov=gofile_tool --cov-branch --cov-fail-under=100 --cov-report=term-missing
python -m ruff check src tests tools examples typings
python -m ruff format --check src tests tools examples typings
python tools/dev.py check                                    # the full quality gate
```

- The offline suite needs no token and no network. On the current line it collects **`3,757` tests
  in `346` test modules** (`3,752` pass, `5` skip on this checkout: `git-lfs` and the optional
  curl interoperability smoke are unavailable) on Python 3.13/Linux, with statement+branch coverage
  **`100` percent**. Older checkouts keep their own numbers and must not be mixed: the `0.2.4`
  baseline collected `3,095` tests in `318` modules at commit `9971cb6`, and the `v0.2.4` tag
  `8cfc719` collected `2,612` tests in `292` modules. The gate requires `fail_under=100`, so any
  uncovered statement or branch fails it; re-measure your own checkout with
  `pytest --collect-only`. The full suite also passes on Python 3.11, 3.12 and 3.14.
- Local HTTP fixtures cover crash subprocesses, malformed responses, source replacement, locks,
  throttling, refresh identity, i18n and error mapping, each with a regression test.
- Live smoke against fixtures owned by the test account is opt-in:
  `tools/smoke/validate_live_*.py`.
- CI matrix: Ubuntu/macOS × Python 3.11–3.14 — push to the repository and let CI prove the
  platform. Windows is not in the matrix and is not supported yet
  ([help wanted · #94](https://github.com/ifprogod/gofile-tool/issues/94)): the runtime relies on
  POSIX descriptors (`dir_fd`, `os.pwrite`, `os.fchmod`), so the suite cannot run there. Docker
  runtime and long soak runs need separate validation before deployment.
- `tools/quality/check_doc_parity.py` runs in the `docs` task and compares all `38` documentation
  pairs on three levels. Every pair must carry the same heading sequence and the same number of
  fenced code blocks, table rows and list items. Each `##` section is then compared on its own —
  `###`/`####` count, block counts, numbers, the order of its headings, code blocks, tables and
  lists, and the identifiers each side marks up as code (a `--flag`, a `SCREAMING_CASE` constant, a
  word shouted in full caps such as `HEAD` or `TARGET`, a dotted key, a file name, a single-word
  command) — matched by section number when both files
  number them and by position when they do not, so a stale figure cannot hide by drifting from one
  section into another, a swapped table cannot pass on counts alone, and one page cannot render
  `--lang` as code while the other leaves it as plain text. The `README.md`/`README.vi.md` pair is held to one extra contract: its table of contents
  must list every section with an anchor that matches the heading slug. Both scopes also require every example `gft` command to appear in
  both files: comments are translated, the command is not. Only locale digit grouping
  (`10,000` vs `10.000`), the decimal separator (`2.0` vs `2,0`) and unit spelling (`7200s` vs
  `7200 s`) are treated as equivalent.

```bash
python tools/quality/run_python_matrix.py
```

## 21. Building and PyPI releases

```bash
python -m pip install build twine
python -m build
python -m twine check --strict dist/*
python tools/quality/check_release_artifacts.py --artifacts dist
```

`python -m build` is an ordinary build; the setuptools sdist can differ in hash between two runs.
The release workflow builds from two independent source archives with the same toolchain and
`SOURCE_DATE_EPOCH`, canonicalizes gzip/tar with `tools/quality/reproducible_sdist.py`, then
compares both artifact sets. That does not prove reproducibility across other toolchains or
machines. The canonicalizer accepts only trusted local build artifacts and never overwrites an
existing output.

The PyPI long description is **compiled separately in `docs/PYPI_OVERVIEW.md`**
(`tools/quality/build_pypi_description.py`; CI checks that the two agree). Release checklist in
short:

1. A never-uploaded version (PEP 440); `CHANGELOG` fully updated.
2. `pytest` + 100% coverage + `ruff` + `twine check` + a clean wheel install in a fresh venv.
3. Artifacts carry no tokens, journals or test-data caches.
4. Create a GitHub Release for tag `vX.Y.Z`: the `Release` workflow
   (`.github/workflows/release.yml`) re-runs every check, builds, attaches
   wheel/sdist/SBOM/`PROVENANCE.json`/`SHA256SUMS` to the Release and uploads to PyPI through
   **Trusted Publishing** (OIDC, no stored token) with attestation provenance; **an existing
   version can never be overwritten**, a fix is a new version (for example `0.2.0` → `0.2.1`), and
   old releases are yanked rather than deleted.

Trusted Publishing needs a one-time declaration on PyPI (Manage → Publishing → GitHub: owner
`ifprogod`, repository `gofile-tool`, workflow `release.yml`, environment `pypi`).

Before uploading: run all 5 checks in section 20 and the commands above; after publishing,
smoke `gft --version` from a fresh install; yank an old release only with a real reason and its own
approval.

The release workflow also creates a CycloneDX SBOM for one **default runtime** resolution in a
separate venv from the wheel; the SBOM excludes extras/dev packages that were not installed and
never replaces provenance or signatures. The SBOM tool pins versions directly, which does not mean
every transitive tool dependency is hash-pinned.

See the [release process](docs/development/releasing.md) for packaging and upload.

## 22. Troubleshooting

| Symptom | Fix |
|---|---|
| `gft` not found | Activate the right environment; try `python -m gofile_tool --help` |
| `COLLISION` with `--export-token` | The token file already exists: keep the old one, use a new path; use `--force` only for a deliberate replacement |
| `File or directory not found` | Wrong file or folder path — the message names the missing target |
| `Cannot safely open upload source` / `Source symlinks are not allowed` on macOS | `/tmp`, `/var`, `/etc` are system symlinks; a source directly inside a symlinked directory is refused — use the real path (`/private/tmp/...`) |
| `WEBSITE_TOKEN_UNAVAILABLE` | Install `gofile-tool[browser]` + `python -m playwright install chromium`; `gft doctor` reports the detailed state |
| `ACCESS_DENIED` | Check token, rights and content code; HTTP 401/403 does not prove the content ID exists or that Premium is the cause |
| `PREMIUM_REQUIRED` | The service explicitly reports a tier gate for that operation; do not try to bypass it |
| `AUTH_REQUIRED` on a directory upload | An owner token, `--folder-id` and `--job-dir` are all required |
| `AUTH_REQUIRED` from `gft repo snapshots`/`check` | Encrypted repositories need `--key-env` for every action (snapshot metadata is encrypted too) |
| `PASSWORD_REQUIRED` | Put the password in an environment variable and pass its name through `--password-env` |
| `COLLISION` while downloading | The destination holds different content — change the output directory or reconcile it yourself |
| `BUSY` | Another process holds the destination lock |
| Source changed / plan mismatch | Stop writing to the source and build a new plan; never force the integrity check off |
| Job shows `inflight` | Reconcile against the remote first; never delete the journal to replay blindly |
| `DEADLINE` | Inspect the journal and the remote state before raising `--deadline` |
| Want Vietnamese messages | Add `--lang vi` or set `GFT_LANG=vi` |
| No `gft mcp` | Use `gft-mcp` (Python ≥ 3.11 + extra `[mcp]`) |

When reporting a bug: version, OS/Python, the redacted command, `error.code` and minimal input.
Never send tokens, passwords, private URLs or an unreviewed journal.

## 23. Documentation and license

- [Vietnamese README](README.vi.md) · [Documentation index](docs/README.md)
- [Blog: automating Gofile uploads without losing data](docs/blog/automating-gofile-uploads.md) · [Tutorial: CI/CD pipelines and agent uploads with `gft`](docs/tutorials/cicd-and-agent-automation.md)
- [CLI reference](docs/reference/cli.md) · [Automation contract](docs/reference/automation-contract.md) · [Runtime limits](docs/reference/limits.md)
- [Migration](docs/guides/migration.md) · [MCP guide](docs/guides/mcp.md)
- [Architecture](docs/development/architecture.md) · [Testing](docs/development/testing.md)
- [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Code of Conduct](CODE_OF_CONDUCT.md)

Licensed under [Apache License 2.0](LICENSE). MIT notices for original code are preserved in
[LICENSES/MIT-original.txt](LICENSES/MIT-original.txt); see [NOTICE](NOTICE).

This project does not claim to be an official Gofile client and makes no promise to get around
the service's limits.

## 24. Terminal presentation and performance

The real screen recording of `gft 0.2.6` is at the [top of this README](docs/assets/quickstart.gif),
and the live upload bar is [right below](docs/assets/progress-bar.gif). A synthetic Rich rendering
of `gft commands` (illustrative data) is in the [CLI reference](docs/reference/cli.md).

![Terminal session showing the live upload bar advancing file by file during a real recursive upload](docs/assets/progress-bar.gif)

*The rich upload bar in a real transfer: the Status spinner covers planning, then the bar owns one stable terminal line while eight files upload.*

### Output modes

- **Auto:** Rich on a terminal; a single JSON document with no ANSI when piped or redirected.
- **Rich:** result tables, clear status wording, binary size units and restrained colour.
- **Plain:** simple text for minimal terminals; error/success never depends on colour.
- **JSON:** the unchanged schema with every file result; for automation and full archives.

```bash
gft doctor --local --format rich
gft info CONTENT_ID --format plain
gft download CONTENT_ID -o ./downloads --format rich --no-color
gft download CONTENT_ID -o ./downloads --json > result.json
gft help download
```

Rich tables show at most 50 rows by default (`--rows 1..100000`, `--width 40..1000`) so the
terminal does not flood during large downloads or listings; the footer reports how many rows are
shown. This is presentation only: no result leaves JSON and no file leaves the transfer.
Filenames render as literal text and never execute Rich markup. `--no-color` and `NO_COLOR`
disable colour; JSON never gains a spinner or banner.

### Reading progress and speed correctly

The spinner only shows that the command is alive, not a download percentage. The tool invents no
ETA and no unmeasured throughput. `--workers 1..1024` controls parallel files, **`--segments
1..128`** splits one large file into parallel HTTP `Range` segments (`>= 1 MiB` each, written with
`os.pwrite`), and **`--upload-workers 1..256`** speeds up recursive uploads.

Streaming never loads the whole payload into RAM (a `1 MiB` read buffer). Help and version
never import Requests, Playwright, QuickJS or MCP.

## 25. Download queue: the complete example

Since `0.2.3` the download queue is a first-class command, **`gft queue`** (`gft q`), while
`python -m gofile_tool.jobs.download_queue` stays compatible:

```bash
gft queue add CONTENT_ID --queue-dir ./jobs-download --out ./downloads --workers 16
gft queue list --queue-dir ./jobs-download
gft queue status JOB_ID --queue-dir ./jobs-download
gft queue run JOB_ID --queue-dir ./jobs-download --token-file ./owner.token --auth-mode quickjs
gft queue drain --queue-dir ./jobs-download --jobs 8 --token-file ./owner.token --auth-mode quickjs
gft queue cancel JOB_ID --queue-dir ./jobs-download
gft queue run JOB_ID --queue-dir ./jobs-download --token-file ./owner.token --auth-mode quickjs --resume
```

Replace `JOB_ID` with the identifier returned by `add`/`list`. Limits: **`1,000,000` jobs per
queue**, **`512 MiB` per journal**, **`1..1024` file workers**, and **`1..128` parallel jobs** with
`gft queue drain --jobs`. A job binds to an account fingerprint and never stores a token, password
or direct link. Full guide: [queue operations](docs/guides/operations-and-queue.md).

## 26. Documentation map and upgrade procedure

- New here: [install/upgrade/uninstall](docs/guides/installation.md).
- Need every flag and default: the [parser catalogue](docs/reference/cli-options.md).
- Python integration: [SDK lifecycle and exceptions](docs/guides/python-sdk.md).
- Diagnostics and recovery: [troubleshooting](docs/guides/troubleshooting.md), [rclone integration](docs/guides/rclone.md).
- Downloads in depth (segments, cache, region probe): [downloads](docs/guides/downloads.md).
- `gft.policy.toml` guardrails: [policy and guardrails](docs/guides/policy-and-guardrails.md).
- Coming from 0.2.1: [migration](docs/guides/migration.md); the MCP dependency moved from SDK 1.30 to 2.3.
- Releasing: [release procedure](docs/development/releasing.md) — build from a clean commit, check the
  artifacts, and install the wheel in a separate environment before publishing.

No public documentation repository or website is configured at the moment. The documentation links
here are meant for a source checkout or sdist; the PyPI description is standalone and only uses real
public URLs. Check the schema and exit codes rather than parsing terminal tables or translated error
sentences. Before upgrading, back up private tokens and journals; never replay a mutation with an
unknown outcome just to "try the new version".

## 27. Presentation and command discovery

[Full CLI workflows](docs/guides/cli-workflows.md) ·
[Parser-generated option catalogue](docs/reference/cli-options.md) ·
[Vietnamese workflows](docs/guides/cli-workflows.vi.md).

```bash
gft commands --group transfer
gft examples dl
gft commands --format rich --theme violet --width 100 --rows 12 --compact
gft ck -p weekly --format rich --theme ocean
```

`commands` lists commands, groups, aliases and examples; `examples COMMAND` filters by
command/alias. Add `--group` or `--search` to find things quickly. Everything is offline: no example
is executed and no account/client/token is created. Remote examples still need real rights when an
operator runs them for real.

| Option | Scope and effect |
|---|---|
| `--theme cyan/violet/ocean/mono` | Fixed Rich accent; mono uses no colour |
| `--width 40..1000` | Width of Rich output; the terminal width is auto-detected by default |
| `--rows 1..100000` | Row cap for Rich tables, default 50; never truncates JSON/plain |
| `--compact` | Single-line header instead of a panel, never hiding errors/warnings |
| `--json` | Full data, wins over format; no ANSI or spinner |
| `--no-color` / `NO_COLOR` | Disables colour independently of the theme |

File, check-job, target-preview, profile-name and command-catalogue tables have their own
renderers. Any other structure still renders JSON. File/target names are literal `Text` and never
execute markup. Theme/rows/width change no file filter, worker, rate or data. Check still defaults
to JSON; profile/catalogue default to auto (Rich on a terminal, JSON when piped). Presentation never
changes the help layout. The only spinner lives in the supervisor; no fake percentage/ETA is created
for check or local commands. Check previews are labelled PREVIEW.

Profile commands, also part of this vocabulary:

```bash
gft profile path
gft pf resolve weekly
gft config list --format rich --theme violet
```

`profile`, `pf`, `config` and `profiles` are one command group. `path` only reports the file
location and whether it exists — it neither creates nor reads a configuration. `resolve` shows the
command, target and argv produced by the **stored** options without touching the network or loading a
token; it is not a trace of another invocation or of all SDK defaults. Configured paths and metadata
can be sensitive: protect the logs. Profiles still do not store execute/yes/force consent, so a real
download needs `-x` from the current invocation.

## 28. Profiles and CLI configuration

No need to repeat a long flag string on every run. The canonical command is **`gft`**; `gf` works
too. The old name `gft-check-downloads` stays compatible but is no longer the recommended syntax.
Previous commands and flags keep working.

| Task | Short syntax |
|---|---|
| Download a file/folder to keep | `gft dl CODE -o downloads` (`d` is download too) |
| Upload | `gft up FILE` (`u` is upload too) |
| Verify a download then delete it | `gft ck links.txt` (`check` is the full name) |
| Create a sample configuration | `gft profile init` |
| List / show / validate a configuration | `gft profile list`, `gft profile show weekly`, `gft profile validate` |
| Use a configuration for any command | `gft dl CODE -p fast` |
| Disposable check with a configuration, explicitly executed | `gft ck -p weekly -x` |
| Focused help | `gft help ck`, `gft help dl`, `gft profile --help` |

### Profiles: configure once, type less next time

`gft profile init` creates a **create-only** JSON file, never overwriting an existing one, with
mode 0600 on POSIX: `~/.config/gofile-tool/profiles.json` (or
`$XDG_CONFIG_HOME/gofile-tool/profiles.json` when that variable holds an absolute path). Edit it in
a text editor; it runs no Python or shell. `--config FILE` selects another file for profile
commands or for a `-p NAME` invocation. Without `-p` no configuration is read and older command
behaviour is unchanged. Profiles work for every CLI command group.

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
        "deadline": "2h",
        "min-free-bytes": "1GiB"
      }
    },
    "fast": {
      "command": "download",
      "options": {"workers": 8, "limit-rate": "5MiB/s"}
    }
  }
}
```

Profile names: letters/digits/`_`/`-`, at most 64 characters. `options` uses long flag names
**without** `--`. Value flags take strings/numbers; switch flags take booleans (true adds the flag,
false omits it). There is no interpolation of environment variables, `~`, includes or commands;
relative paths resolve against the **working directory at run time**, not against the JSON file —
use absolute paths with schedulers. A configuration is at most **16 MiB**, must be a regular
non-symlink file, and a configuration error never prints a secret value.

**Precedence:** current flags > profile options > CLI defaults. A current target replaces the
profile target. `gft -p weekly` alone takes the command from the profile. When you write the command
explicitly, the command/alias must match the profile so the wrong task cannot run. `--unlimited`
overrides a profile budget and vice versa. `--verify` overrides `no-verify`;
`--continue-on-error` overrides `fail-fast`; `--forward` overrides `reverse`. Short value flags can
be attached: `-j4`, `-w8`, `-pweekly`.

Profiles may not store `execute`, `yes`, `force`, raw tokens/passwords, `token-stdin`,
`export-token`, raw `value`, sandbox disabling, or a proxy carrying user/password. Store only a
`token-file` **path** or a `password-env` **variable name**; secrets stay outside the configuration.
Real-download consent still needs `-x` on every run, and operations that need `--yes` still take it
directly. A profile creates no daemon, schedule or account. `profile validate` checks structure,
flag names and types plus check preflight; it does not verify network access, ownership or that
every remote command will succeed.

### Extra flags and units

- Common: `-w` workers, `-t` timeout, `-r` retries, `--rate` as an alias of `--limit-rate`; `-n` as
  `--dry-run` for existing transfers; `--verify` re-enables hashing that a profile disabled.
- Bytes: `--min-size 1MiB`, `--max-size 2GiB`, `--rate 5MiB/s`. `KB/MB/GB/TB` are decimal,
  `KiB/MiB/GiB/TiB` binary. Byte sizes must resolve to a whole number of bytes; plain byte counts
  still work. Rates may be fractional; `0` means no rate limit.
- Time: `--timeout 30s`, `--deadline 2h`; accepts `s/m/h/d` or plain seconds.
- Check only: `-x` execute, `-n`/`--dry-run` offline preview, `-b`/`--budget` alias of `--max-bytes`,
  `-U` unlimited, `-j` jobs, `--offset N` skips N deduplicated links, `--take N` takes at most N,
  `--reverse` reverses the selected slice, `--forward` restores the original order.
- `--fail-fast` cancels cooperatively after the first failed link; the default continues with the
  other links. Parallel mode can still have links in flight, so there is no promise of an instant
  stop or a rollback.
- `--report FILE` writes a private JSON report and **never overwrites**, symlinks included; stdout
  still carries the result. Choose a fresh report name per run: an existing report is refused before
  downloading. A report write error can make the exit code 6.

Short example: `gft ck -p weekly -x -j4 --take 20 --budget 2GiB`. `--json` forces JSON even when a
profile selects another format; check also accepts `--format auto`. Check help groups
execution/budget, selection, storage, network and report. Bash/zsh/fish completion also covers
check/profile, short flags and the new flags.

## 29. Disposable batch download checks

The extra command **`gft check`** (or `python -m gofile_tool.jobs.temp_downloads`) runs one pass and
exits, suitable for manual use or cron. This is a **download check**, not a renewal API, and it
guarantees no retention reset. Per the [Gofile FAQ](https://gofile.io/faq), free content has 10 days
of inactivity and downloads can help keep content longer; the provider publishes neither the
qualifying byte/threshold nor the exact reset moment. Opening a page, checking metadata or
downloading only part of the content is no proof of an extension. Custom expiry still applies. Cold
links, Premium/API rights, passwords and account/IP limits remain Gofile's decision; the tool does
not bypass them.

Create `links.txt`: one code or `https://gofile.io/d/...` URL per line; blank lines and lines
starting with `#` are skipped, duplicates removed, at most `1,000,000` input lines. Only use content
you are allowed to download. No new account is needed or created.

```bash
# Offline preview: reads no metadata, decides no alive/dead state, downloads nothing
gft ck links.txt

# Sequential: download a link's files -> delete that link's payload -> next link
# Uses an existing private token file; never put a token in argv/chat/logs
gft ck links.txt --execute \
  --token-file /private/owner.token --max-bytes 10737418240 \
  --jobs 1 --workers 4

# Unlimited total bytes (an explicit choice), four links at a time
gft ck links.txt --execute \
  --token-file /private/owner.token --unlimited --jobs 4 --workers 4 \
  --limit-rate 5242880 --deadline 21600 --min-free-bytes 1073741824
```

The token can also come from `GOFILE_TOKEN`; a token file must be a private regular file, not a
symlink (`chmod 600` on POSIX). Without a token, execute is refused and no guest is created
silently. `--password-env VAR_NAME` reads a shared password from the environment; a literal password
on the command line is never accepted.

| Option | Meaning |
|---|---|
| `--execute` | Allows network/real downloads; without it the run is always an offline preview |
| `--max-bytes N` / `--unlimited` | Choose exactly one when executing; no small fixed quota is imposed |
| `--jobs N` | Simultaneous links, `1..256`, default 1 |
| `--workers N` | Simultaneous files per link, `1..1024`, default 4; product `jobs×workers <= 4096` |
| `--temp-root PATH` | Existing non-symlink parent for temporary directories; OS temp by default |
| `--min-free-bytes N` | Free-space margin, default 64 MiB; not a hard disk quota |
| `--limit-rate N` | Shared payload rate in bytes/second; 0 means unlimited |
| `--deadline N`, `--timeout N`, `--retries N` | Whole-run deadline (default 7200 s), request timeout (30), retries (2, at most 100) |
| `--include`, `--exclude`, `--min-size`, `--max-size`, `--max-files` | SDK selection filters; `max-files` defaults to `10,000,000` per link |
| `--no-verify` | Skips hash checks but keeps size checks; verification is on by default |
| `--refresh-links`, `--auth-mode browser/quickjs/auto/api`, `--proxy` | Reuse the existing SDK mechanisms; `quickjs` or `auto` recommended |
| `--lock-dir PATH` | Private shared lock directory across runs; rejects overlapping runs |
| `--format json/plain/rich`, `--no-color` | JSON is the default, which suits schedulers |

**The budget is not the total bytes on the wire.** The `observed_payload_bytes` counter sees a chunk
after HTTP already received it; `admitted_payload_bytes` only admits a chunk while budget remains.
Received bytes can overshoot the limit because of in-flight chunks (up to 1 MiB per worker per read),
and a retry can count bytes again. Headers, metadata and browser traffic are not counted. The rate
limiter also runs after chunk reception. Reaching the limit stops new links from starting; remaining
links are recorded as `not_started`, never faked as success. Choosing unlimited still respects the
deadline, the free space and Gofile's rules.

Each link gets its own fresh private subdirectory, removed when that link finishes or fails. Parallel
mode keeps the payload of running links until each link finishes; the whole batch is never retained.
Within one link, completed files stay until that link ends. `--workers 1` processes files
sequentially but does not delete file by file inside a link. The free-space check is only a
best-effort margin, so leave room for the links in flight. Nothing outside the directories created by
the current run is ever removed. Ctrl+C asks for cooperative cancellation and waits for workers
before cleaning up; a blocked request can wait for its timeout. SIGKILL, SIGTERM or a power loss can
leave `gft-download-check-*` directories behind; inspect and remove only your own directories once
you are sure no process is using them. There is no automatic stale-directory scan or deletion.

JSON keeps the input order and the `downloaded`, `failed`, `no_files`, `not_started` states, failed
file counts and error codes; it emits no direct URL, token, password or raw exception.
`retention_reset: null` is deliberate — no extension is claimed. A link counts as successful only
when it had at least one file and every selected file downloaded; a partial failure returns exit code
5, bad input 2, missing auth 3, lock busy 4, filesystem 6, Ctrl+C 130. No last byte on disk is kept as
a backup: this is a download-then-delete pass.

### Scheduling outside, never a daemon

Sample cron (switch to your own absolute paths, use only a schedule that fits Gofile policy, and
protect tokens and logs with private permissions):

```cron
0 3 * * 1 /opt/gft/venv/bin/gft ck -p weekly -x --config /private/profiles.json >> /private/download-checks.jsonl 2>> /private/download-checks.stderr
```

Keep the same `--lock-dir` for every run so the application lock stops two runs from overlapping
(never change the lock directory to dodge a run in progress). Manage log rotation yourself and test a
small run first. Do not treat a download schedule as permanent storage.

## 30. Streaming, encrypted archives, sync, dedup, clone and Agent Skill

Releases `0.2.3` and `0.2.3 experimental beta 1`–`5` add a zero-temp-disk transfer ecosystem, safe
archiving, smart synchronisation and an AI Agent skill bundled directly in the project:

### 30.1. UNIX pipe streaming (`stream-upload` / `stream-download`)

```bash
tar -czf - ./logs | gft stream-upload --name logs.tar.gz --folder-id FOLDER_ID --upload-region fastest --token-file ./account.token --auth-mode quickjs --json
gft stream-download CONTENT_ID --token-file ./account.token --auth-mode quickjs > ./restored_logs.tar.gz
```

No temporary file on disk: SHA-256 + MD5 are computed on the stream concurrently and compared with
Gofile's server-side MD5 before success is confirmed.

### 30.2. Folder archiving & `GFTENC01` encryption (`archive-upload` / `archive-download` / `encrypt` / `decrypt`)

```bash
GFT_KEY='strong-secret' gft archive-upload ./project --folder-id FOLDER_ID --key-env GFT_KEY --token-file ./account.token --auth-mode quickjs --json
GFT_KEY='strong-secret' gft archive-download CONTENT_ID -o ./extracted --key-env GFT_KEY --token-file ./account.token --auth-mode quickjs --json
GFT_KEY='strong-secret' gft encrypt ./backup.sql -o ./backup.sql.gftenc --key-env GFT_KEY --json
GFT_KEY='strong-secret' gft decrypt ./backup.sql.gftenc -o ./backup.sql --key-env GFT_KEY --json
```

`SafeTarExtractor` hard-blocks path traversal (`..`), absolute paths, symlinks, hardlinks, FIFO/device
nodes and strips the `setuid`/`setgid` bits.

### 30.3. Zero-disk chunking (`pack-upload` / `pack-download`), 4-mode sync (`sync`), deduplication (`dedup`) & cloud clone (`clone`)

```bash
# Slice a large file with _SliceStream (0 bytes of temp disk) and reassemble it with a whole-file SHA-256 check:
gft pack-upload ./dataset.bin --chunk-size 64MiB -w 16 --folder-id FOLDER_ID --token-file ./account.token --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored -w 16 --segments 8 --token-file ./account.token --auth-mode quickjs --json

# Incremental (size, md5) sync: push, --pull, --mirror --yes, or --bidirectional:
gft sync ./dataset --folder-id FOLDER_ID -w 16 --auth-mode quickjs --token-file ./account.token --json
gft sync ./dataset --folder-id FOLDER_ID -w 16 --mirror --yes --auth-mode quickjs --token-file ./account.token --json
gft sync ./dataset --folder-id FOLDER_ID -w 16 --bidirectional --auth-mode quickjs --token-file ./account.token --json

# Audit/prune remote duplicates and clone server-side:
gft dedup FOLDER_ID --recursive --auth-mode quickjs --token-file ./account.token --json
gft dedup FOLDER_ID --recursive --apply --yes --auth-mode quickjs --token-file ./account.token --json
gft clone SHARE_CODE --destination FOLDER_ID --auth-mode quickjs --token-file ./account.token --json
```

### 30.4. Official bundled Agent Skill (`gft skill` & `skills/gofile-tool/`)

The official AI Agent skill ships inside the repository (`skills/gofile-tool/SKILL.md`) and inside
the Python wheel (`gofile_tool.skill`), with 3 cross-platform helper scripts
(`preflight_check.py`, `reconcile_inflight.py`, `cleanup_locks.py`):

```bash
gft skill check --json
gft skill path --json
gft skill show --json
gft skill install -o ~/.claude/skills --json
```

## 31. Development history `0.2.3`–`0.2.4`

> **Timeline audit note:** the entries below carry dates from `2026-12-07` to `2026-12-15`, after
> the fixed audit mark of `2026-12-04`. In this audit they are treated as unverified
> metadata/changelog, not as proof that a release or a test run happened. Confirm dates and
> artifacts before publishing.

Version `0.2.3 beta thử nghiệm 1` adds block-deduplicated repositories, erasure coding, local protocol gateways, `AsyncGofile` HTTP/2, and MCP v2 with five core dependencies; the hardening update adds `defusedxml` for XXE/DTD-safe WebDAV XML parsing:

Version `0.2.3 beta thử nghiệm 2` (2026-12-07) is the post-audit hardening release: it resolves 38 audit findings (35 code fixes, 1 documentation fix, 2 probe false positives locked down by regression tests) and 10 follow-up defect groups; snapshot metadata of encrypted repositories is now encrypted, so `snapshots`/`check` need `--key-env`; and `gft git-lfs` is covered by integration tests against the real `git lfs` binary. See the [CHANGELOG](CHANGELOG.md).

Version `0.2.3 beta thử nghiệm 3` (2026-12-07) is the follow-up hardening release: it resolves the fail-safe items left by the second review round (hash cache, `BandwidthLimiter`, MCP client lifecycle, control plane, `jobs/journal/`, `jobs/watcher.py`), adds the `key_env` argument to the `gofile_repo_snapshots` MCP tool, makes `gft-mcp --transport streamable-http` bind an explicit policy (`--host`/`--port`/`--path`, default `127.0.0.1:8000/mcp`), installs `git-lfs` in the CI workflow, and syncs `skills/gofile-tool/` with the bundled skill. See the [CHANGELOG](CHANGELOG.md).
Version `0.2.3 beta thử nghiệm 4` (2026-12-07) is the cross-process hardening release: the control plane rolls a principal back when its audit record cannot be written, `append` terminates a record that lost its newline, and readers ignore a fragment that is still being written; `gft-mcp --transport streamable-http` validates `--host` and the port before starting and enables DNS-rebinding protection for every loopback bind; real multi-process tests cover both. See the [CHANGELOG](CHANGELOG.md).
Version `0.2.3 beta thử nghiệm 5` (2026-12-07) is the repository restructure: no CLI, SDK, or MCP behaviour changes; `164` test modules at that time are grouped by package (`tests/unit/<package>/`), repository contracts (`tests/contract/`), and cross-package regressions (`tests/regression/`, removed in `0.2.3`); `42` files were renamed after their module; `tests/contract/layout/` locks the layout as a test. See the [CHANGELOG](CHANGELOG.md).

Version `0.2.3` (2026-12-13): every runtime module of `400` lines or more is now a package, no test module is `400` lines or longer (`291` modules in `32` groups), large uploads hash on two threads and are not re-hashed after the transfer, the recursive-upload journal checkpoints at most every `0.2 s`, FastCDC chunking is about `1.7x` faster, every public definition of the internal modules has a docstring, and `docs/reference/limits.md` lists every runtime limit; this release adds `gft job-status --summary` and the performance, journal, reliability, and documentation fixes. See the top section of the [CHANGELOG](CHANGELOG.md).

Version `0.2.4` (2026-12-14): the patch for Python builds without hard links (Termux on Android), `gofile_tool` no longer reads `os.link` at import, so `gft tui` and every other command start; every no-clobber publication (download `commit()`, tar extraction, envelope encryption, key files, storage) goes through `link_noreplace` and still never replaces an existing destination. No flag, default, exit code, file format, or public import path changed. See the top section of the [CHANGELOG](CHANGELOG.md).

```bash
# 1. FastCDC content-defined deduplicated snapshots (Gear rolling hash):
gft repo --repo-action init --folder-id FOLDER_ID --token-file ./account.token --json
GFT_KEY='secret' gft repo ./workspace --repo-action backup --folder-id FOLDER_ID --tag v1 --key-env GFT_KEY --token-file ./account.token --json
GFT_KEY='secret' gft repo --repo-action restore --folder-id FOLDER_ID --snapshot-id latest -o ./restored --key-env GFT_KEY --token-file ./account.token --json
gft repo --repo-action check --folder-id FOLDER_ID --prune --yes --token-file ./account.token --json
# Encrypted repositories: snapshots/check need --key-env too; snapshot metadata is GFTENC-encrypted with the chunks
GFT_KEY='secret' gft repo --repo-action snapshots --folder-id FOLDER_ID --key-env GFT_KEY --token-file ./account.token --json

# 2. GF(2^8) Reed-Solomon parity, manifest inspection + 0-byte staging direct unpack:
gft pack-upload ./huge.iso --chunk-size 64MiB --parity-shards 2 -w 16 --folder-id FOLDER_ID --token-file ./account.token --auth-mode quickjs --json
gft pack-inspect CONTENT_ID --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored --direct-unpack -w 16 --token-file ./account.token --auth-mode quickjs --json

# 3. Public X25519 / Argon2id encryption (GFTENC02), Ed25519 signatures & single-member .gftidx extraction:
gft keygen --key-type x25519 -o ./recipient.key.json --json
gft keygen --key-type ed25519 -o ./signer.key.json --json
gft archive-upload ./project --folder-id FOLDER_ID --archive-compression none --token-file ./account.token --auth-mode quickjs --json
gft archive-extract CONTENT_ID --member src/main.py -o ./single --auth-mode quickjs --json

# 4. Local protocol gateways (HTTP 206 Range / WebDAV / S3), Git LFS, watch, lifecycle & Rich TUI:
gft serve CONTENT_ID --protocol http --bind-host 127.0.0.1 --port 8080 --auth-mode quickjs
gft serve FOLDER_ID --protocol webdav --port 8081 --token-file ./account.token
gft serve FOLDER_ID --protocol s3 --bucket artifacts --port 9000 --token-file ./account.token
gft git-lfs FOLDER_ID --lfs-mode config --json
gft watch ./dataset --folder-id FOLDER_ID --hash-cache ./.gft-hashes.sqlite --max-cycles 1 --token-file ./account.token --json
gft lifecycle FOLDER_ID --lifecycle-action audit --warn-days 7 --token-file ./account.token --json
gft tui --once --token-file ./account.token
```

---

**If this tool saves you time, a GitHub star is the simplest way to help it grow** — one click makes the project much easier to find: **[⭐ Star on GitHub](https://github.com/ifprogod/gofile-tool)**
