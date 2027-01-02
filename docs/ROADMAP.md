# Roadmap

> **Tóm tắt tiếng Việt.** Bản đồ đường đi này mô tả hướng phát triển của `gofile-tool` sau `0.2.4`: những gì
> được hoạch định, những gì chủ động nằm ngoài phạm vi, và cách đề xuất thay đổi. Đây là tuyên bố định hướng,
> không phải lịch cam kết; không mục nào được hứa cho một bản phát hành cụ thể.

This document describes the direction of `gofile-tool` after `0.2.4`. It is a **direction, not a committed
schedule**: the order may change and some items may be dropped. Every proposal is considered through an
[issue](https://github.com/ifprogod/gofile-tool/issues/new/choose).

> **Verification note (`2026-12-19`):** the `2026-12-14` and `2026-12-15` dates below are dates recorded in this roadmap snapshot, not future dates. This document does not independently confirm publication/registration status; verify tags and artifacts before treating them as releases. The upgrades in `0.2.5` (released 2026-12-21) are not part of `0.2.4`.

## Project snapshot, `0.2.8` (recorded: 2026-12-20; `0.2.9` is unreleased)

- The `gft` CLI with `75` catalogued commands in `gft commands`, plus the expansion commands the parser accepts on top of the catalogue and the aliases (see `docs/guides/cli-workflows`), Python SDK v3, the MCP server (`gft-mcp`, `12` tools, `4` resources and `3` prompts) and the official Agent Skill.
- Supported line: Linux/macOS on Python `3.11+`, the floor `0.2.5` raised from `3.9+`; Windows is not supported and `gft doctor --local` says so instead of half-working.
- Published on PyPI: `0.1.0` → `0.2.0` → `0.2.1` → `0.2.2` → `0.2.3` → `0.2.4` → `0.2.5` → `0.2.6` → `0.2.7` → `0.2.8`.

### Upgrades released in `0.2.5`

- Python support minimum raised from 3.9 to 3.11 across core/extras; CI now tests Python 3.11–3.14. This is a breaking change for the next release, not a claim about the `0.2.4` baseline.
- MCP SDK moves from 2.3.x to 2.4.x after a Python-floor review and local regression runs.
- MCP publishes the `GofileToolMCPResultV1` output schema for the `ok/data` or `ok/error` envelope; the `data` payload remains tool-specific.
- MCP read-only tools carry `readOnlyHint`, `destructiveHint=false`, and `idempotentHint=true` annotations. These are advisory hints, not replacements for startup grants/scopes. Upload/download are not labeled idempotent.
- CLI/MCP have a `--version` fast path; startup measurements are local observations, not a benchmark commitment.
- Changes in `0.2.5` are not part of `0.2.4`; check tag `v0.2.5` and its artifacts to confirm what shipped.

### Shipped in `0.2.6` (2026-12-25)

Everything below merged on `main` after `0.2.5` and ships in this release:

- **#97–#99:** pack-upload wire compression metrics, rich progress spinner, live progress telemetry.
- **Wave A (#100–#103):** experimental-endpoint labels and cap tables, rate-limiter pacing fix with
  retry double-count guard, token preflight with token notes, automatic age-gated temp-dir sweep.
- **Wave B (#104–#107):** opt-in bearer auth for MCP HTTP transports, opt-in transfer progress
  notifications in MCP tools, legacy `sse` transport behind the shared HTTP policy, response-shape
  contract tests for `restore`/`empty-recycle` (closes #87).
- **Recipes, bench, daemon (#108–#110):** `gft schedule-recipe` (systemd/launchd/Windows units for
  `doctor`, `queue-drain`, `sync-mirror`), `tools.quality.benchmark_rate` (publishable `--limit-rate`
  conformance measurements), `gft daemon` (config-driven command loop with a JSONL journal).
- **Docs & accounts (#111–#115):** post-`0.2.5` docs refresh with tightened skill/Docker
  wording, refreshed docs-site landing stats, legacy `sse` FAQ/CI-CD answers, tier-aware
  `gft account`/`gft quota` diagnostics, and the tested Free vs Premium guide.
- **Release-line features (#116–#119):** `gft reset-token`, the `pack-inspect` compression
  summary, the `pack-upload` resume journal, and the Vietnamese CLI reference audit with
  its scanner.
- **Audit follow-through (#120):** the completeness analysis report and its ten tracked
  feature-gap issues (#127–#136: journal GC, same-source lock, MCP search/links,
  live-smoke workflow, ecosystem snapshot, serve matrix, Windows).
- **Dependency refresh (#121–#126):** mypy, coverage, zstandard, hypothesis,
  cyclonedx-bom and the upload-pages-artifact action, with the release SBOM pin
  derived from the lock file.
- **Quality gates & docs sync (#137, #138):** Vietnamese help-line and EN/VI pair-parity
  scanners inside `tools/dev.py check`, the owner-only resume journal, the `resumed:`
  output line, and the full documentation sync.

### Shipped in `0.2.7` (2026-12-29)

These commits were promoted to a release on `2026-12-29`: tag `v0.2.7`, the PyPI artifact and the
container image all build from this tree. The `gft commands` catalogue reports `75` commands and
the parser accepts `11` further expansion commands on top of it (measured on `main`, 2026-12-20).

- **#142:** container image publishing to GHCR on `v*` tags, hint-only manual-web errors, supervised
  `daemon` recipe.
- **#143:** opt-in live drift detector (`.github/workflows/smoke-live.yml` +
  `tools/smoke/validate_live_cycle.py`; closes #134). It needs the `GOFILE_SMOKE_TOKEN` secret and has
  never been run for real.
- **#144:** `gft history` — which job uploaded a file and what its remote content id is.
- **#145:** `gft webui` — read-only journal dashboard behind a per-process access token.
- **#146:** `PLATFORM_SUPPORT` doctor check, phase 0 of #94 (`gofile-tool` is Linux/macOS; Windows is
  not supported).
- **#147–#148:** changelog for the then-unreleased `0.2.7` (its headings live in `CHANGELOG.md`) and the documentation sweep for the list above.
- **#149:** full documentation audit (measured module/test counts with a drift guard, `0.2.6`
  chronology, index coverage, `gft webui` guide, VI spacing).
- **#150 (issue #133):** read-only MCP `gofile_search` and `gofile_links` tools — the MCP surface
  is now 12 scoped tools, 4 resources, and 3 prompts.
- **#151 (issue #127):** `gft cleanup` also prunes stale `pack-upload` resume journals
  (`--resume-older-than`, default `30d`, preview unless `--apply`).
- **#152 (issue #129):** concurrent `pack-upload` runs on one source serialize on a
  per-digest advisory lock and fail with `BUSY` instead of interleaving journal writes.
- **#157:** repository-wide naming pass — one documentation language convention (`X.md` English,
  `X.vi.md` Vietnamese; `.en.md` retired), kebab-case doc names, and module/test/script renames that
  describe the domain role (`pack/upload.py`, `gateways/http_ranges.py`, `xml_codec.py`,
  `extraction_hardening.py`, `cli/command_help/usage*.py`, `benchmark_rate.py`). The rules now live
  in `docs/development/layout-map.md` §0.
- **#164 (issues #158–#163):** the roadmap carries the help-wanted platform issues.
- **#165:** documentation register pass — the naming and local-state rules are stated in maintainer
  register in `layout-map.md` and the upload/operations guides. No rule, path, or default changed.
- **#166:** CLI contract breaks and landing-page counters found by a real end-to-end run.
- **#167:** a missing local path now maps to `NOT_FOUND`, and argument errors name the command.
- **#168:** four local frontends — `gft version`, `gft env`, `gft support-bundle`, and `gft mcp`
  (catalogue `68` → `72`).
- **#169:** `gft link-info`, `gft update-check`, `gft skill list`, PowerShell completion, and the MCP
  bind test (catalogue `72` → `74`).
- **#170:** `gft mcp --list-tools` and `gft history --export FILE` (create-only JSON Lines export).
- **#171:** `gft doctor --fix-plan`, `gft serve --bind-test`, and `gft env --diff FILE`.
- **#172:** a bare `gft` prints the command overview, and failure hints fit the failure they explain.
- **#173:** `tools/quality/check_links.py` plus `.github/workflows/check-links.yml` — a crawl of the
  deployed documentation site (sitemap, pages, internal, and optional external targets) that runs
  on demand and weekly and never gates a pull request or a deploy.
- **#174:** `tools/quality/link-ignore.txt` keeps links the docs already record as dead out of the
  crawl's failure list, reports them as documented, and names any that resolve again.
- **#154:** `gft state` — read-only inventory of the local state a maintenance run would touch
  (job journals, queue, locks, blob cache, profiles, plugin allowlist, policy) with entry, byte,
  newest-mtime, skipped-symlink, and truncation counts; it opens no client, reads no token, files a
  truncated walk as truncated, and stops at `MAX_ENTRIES` per root.
- **#155:** `--stream-json` progress events for every long-running command: `sync`, `pack-*`,
  `archive-*`, `stream-*`, `dedup`, `repo`, `backup-*`, `lifecycle`, `batch`, `pack-heal`, and
  `verify` accept the flag, advertise it in `gft help COMMAND`, emit `command_start` before the
  first network call, one `item_done` per reported item, and `command_done` with `ok`/`elapsed_ms`
  (a failed run still closes its stream before the error envelope).
- **#153:** Vietnamese coverage ratchet for runtime messages. `gft` gained a template catalog
  (`i18n/catalog.TEMPLATES`): an interpolated message is matched back onto its `{}` template and
  rendered in Vietnamese, so no call site has to change. `tools/quality/check_i18n_coverage.py`
  scans every message handed to an error constructor and fails when coverage drops below the
  recorded floor — measured `608/608` static and `275/275` templated messages (`100%` both).
- Still open from the #120 audit: #135, #136, and the rest of #94 — the Windows write paths need a
  real `windows-latest` CI job before they can honestly be claimed. #127, #129 and #133 are closed.
- New follow-ups filed 2026-12-20 — **#153**, **#154**, and **#155** are all shipped; **#158**,
  **#159**, **#160**, **#161**, and **#163** remain open with #94, #135, and #136.

### Shipped in `0.2.8` (2026-12-31)

Published on `2026-12-31`: tag `v0.2.8`, the PyPI artifact and the GHCR container image all build from this tree.

- **`gft serve --mount DIR` (#199):** the local WebDAV gateway can be mounted as a directory through
  `rclone mount`, with `--rclone-arg` for extra flags and `--dry-run` printing the exact argv. Deliberately a
  wrapper over rclone rather than an in-tree FUSE driver: Gofile returns signed, expiring links and has no rename
  or random write, so a POSIX filesystem would have to fake semantics. Refusals: `MOUNT_UNAVAILABLE` (no rclone),
  `INVALID_INPUT` (non-WebDAV protocol, relative directory, or combined with `--serve-requests`), `UNSAFE_PATH`
  (symlink or missing directory).
- **Busy-port mapping (#200):** a taken port is now `INVALID_INPUT` with an actionable message instead of
  `FILESYSTEM_ERROR` with filesystem advice; `--port 0` is named as the fix.
- **Documentation:** §3 of the rclone guide covers `--mount` in both languages, the migration guide carries a
  `0.2.7` → `0.2.8` entry, and the troubleshooting guide documents the busy-port behaviour.
- **Contribution tiers:** `CONTRIBUTING.md` §5 now explains the `difficulty: starter` / `intermediate` / `advanced`
  labels, and the backlog carries twelve new issues with acceptance criteria (#201–#212): three starter, six
  intermediate, three advanced, including the workflow DSL (#208) and the MCP approval primitive (#209).

## Priority 1, Releases and reliability

| Item | Status | Notes |
|---|---|---|
| PyPI Trusted Publishing with provenance | Registered (2026-12-15) | Publisher on PyPI: owner `ifprogod`, repository `gofile-tool`, workflow `release.yml`, environment `pypi`. The next release goes through OIDC, no API token |
| Maintainer commits show **Verified** | Done (2026-12-15) | The SSH key was added as a **Signing Key**; commits `6810fd0`, `18f5a06` and `4d9d899` now show Verified |
| Confirm issue forms render when logged in | Waiting | The schema is valid; a browser check is still needed |
| Fix upload under macOS system symlinks | Fixed | Shipped in `0.2.5` |
| Release `0.2.5` | Released (2026-12-21) | Includes the macOS symlink fix, new README and PyPI description, author name `hieu`; first release via Trusted Publishing |
| Release `0.2.6` | Released (2026-12-25) | Pack resume journal + wire-compression summary, `gft reset-token`, `gft daemon` + `schedule-recipe`, tier-aware account diagnostics, MCP bearer/progress/`sse`, docs pair gates |
| Release `0.2.7` | Released (2026-12-29) | `--stream-json` for every long-running command, full Vietnamese runtime-message catalogue (602 static + 272 templated), `gft state`/`gft history`/`gft webui`, read-only MCP `gofile_search`/`gofile_links`, `PLATFORM_SUPPORT` doctor check, `cleanup` resume-journal pruning, per-digest `pack-upload` lock, GHCR image publishing, second docs accuracy pass |
| Release `0.2.8` | Released (2026-12-31) | `gft serve --mount` through rclone with `--rclone-arg` and a
  `--dry-run` argv plan, busy-port errors reported as a port conflict instead of a filesystem failure,
  rclone guide §3, migration entry `0.2.7` → `0.2.8`, and contribution tiers with twelve scoped issues |
| Release `0.2.9` | Unreleased | `gft doctor --local` adds an `RCLONE` check for the `serve --mount` dependency ([#202](https://github.com/ifprogod/gofile-tool/issues/202) closed); the seven frontend commands name `--lang` and exit `2` in both spellings ([#207](https://github.com/ifprogod/gofile-tool/issues/207) closed) |
| `gft-mcp --version` | Done — [#1](https://github.com/ifprogod/gofile-tool/issues/1) closed | `--version` prints `gft-mcp {version}` (`integrations/mcp/launcher.py`) |
| `tools/quality/reproducible_sdist.py` when hard links are missing | Done — [#2](https://github.com/ifprogod/gofile-tool/issues/2) closed | Falls back to an exclusive (`O_EXCL`) copy when hard links are denied |

## Priority 2, Documentation and community

- **English translations for the five guides:** complete — `installation`
  ([#3](https://github.com/ifprogod/gofile-tool/issues/3) closed), `troubleshooting`
  ([#4](https://github.com/ifprogod/gofile-tool/issues/4) closed), `mcp`, `python-sdk` and
  `gofile-api-compatibility` all ship a parallel `.md`.
- **More "good first issues"** for small tasks with clear acceptance criteria; see
  [CONTRIBUTING](https://github.com/ifprogod/gofile-tool/blob/main/CONTRIBUTING.md).
- **Help wanted: platform and environment coverage.** These are open because they need hardware, an OS or a
  network that CI does not have, and each one states exactly what a report or a patch should contain:
  - [#158](https://github.com/ifprogod/gofile-tool/issues/158) — Windows QA reports (Windows 10/11, ARM64, Server, WSL2, OneDrive-redirected profiles, long paths). Phase 0 of #94; a `15`-minute checklist per machine.
  - [#159](https://github.com/ifprogod/gofile-tool/issues/159) — platform-correct user directories (`~/Library` on macOS, Known Folders on Windows) with a one-time migration.
  - [#160](https://github.com/ifprogod/gofile-tool/issues/160) — filesystem conformance matrix (NFS, SMB, FUSE, exFAT, case-insensitive APFS, read-only HOME) driven by a stdlib capability probe.
  - [#161](https://github.com/ifprogod/gofile-tool/issues/161) — multi-arch container images (`linux/amd64` + `linux/arm64`) with per-architecture offline verification.
  - [#163](https://github.com/ifprogod/gofile-tool/issues/163) — free-threaded CPython 3.14t, FreeBSD, and a runtime soak harness.
- **Refresh the ecosystem snapshot** in the [Gofile project list](ecosystem/gofile-projects.md) when major changes land.
- **Closed as already implemented ([#162](https://github.com/ifprogod/gofile-tool/issues/162)):** the SOCKS
  concern no longer applies. `PySocks>=1.7.1,<2` is a core runtime dependency (`pyproject.toml`), so
  `--proxy socks5://` / `socks5h://` reaches the network through urllib3's SOCKS transport;
  `tests/fixtures/proxy.py` serves a real SOCKS5 fixture and
  `tests/integration/test_simulator.py` exercises it end to end. A dead proxy port now fails as
  `NETWORK_ERROR` (connection error), not as a missing-dependency error.

## Priority 3, Features

- **Native Windows.** The source uses POSIX descriptors (`dir_fd`, `os.pwrite`, `os.fchmod`) so it does not run on
  Windows yet. A feasibility pass is needed before any promise; until then Windows is supported only through containers or WSL.
- **Local gateway `gft serve` (HTTP 206 / WebDAV / S3).** Keep stabilizing and add tests against real clients.
- **i18n.** Vietnamese and English exist today; more languages only land with a maintainer for them.
- **Official Docker image.** Publishing to GitHub Container Registry is under consideration; today the `Dockerfile`
  is verified in CI and users build it themselves.

## Not planned

- **Going beyond Gofile's limits.** No bypass mode, no password spraying, no exploit work, no unpublished endpoints.
  The tool only does what your account is allowed to do.
- **Auto-started or service-managed daemons.** `gft daemon run` executes an operator-supplied
  schedule loop (JSONL journal, clean SIGTERM stop) but never installs a unit, auto-starts, or manages
  processes; `sync`, `queue drain` and `check` also run explicitly by command or by the system scheduler.
- **Content deletion or publication tools over MCP.** MCP only offers read tools, bounded downloads and uploads into
  operator-specified folders.

## How to propose a change

1. Open an issue with the [right template](https://github.com/ifprogod/gofile-tool/issues/new/choose) and describe the problem before the solution.
2. For large changes (CLI, file formats, MCP protocol), discuss in the issue before writing code.
3. Read [CONTRIBUTING](https://github.com/ifprogod/gofile-tool/blob/main/CONTRIBUTING.md) for how to run the quality gates and the
   [CHANGELOG](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) to see what has changed.
