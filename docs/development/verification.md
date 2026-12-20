# Verification scope and evidence classes (`0.2.4` baseline + historical audit worktree)

This document defines what each validation gate in `gofile-tool 0.2.4` is intended to prove and how to reproduce it. Claims are separated into offline evidence and observations that depend on the upstream service.

> **Temporal/evidence warning (`2026-12-04`):** this repository contains entries dated `2026-12-12`, `2026-12-13`, `2026-12-14` and `2026-12-15`, which are after the audit date here. The web-search index for `gofile.io/api` also returned page age `2026-12-14`, after this cutoff. Those forward-dated measurements, source snapshots, E2E runs, releases and registry events cannot be treated as evidence already executed on `2026-12-04`. The `2026-12-02` live-test claims are pre-existing repository records; this audit did not re-run them or inspect original logs. That historical audit made no live Gofile API/account call.

**Historical audit worktree state (recorded for the `2026-12-04` cutoff):** baseline commit `2e482d2` previously had `2,645 passed, 2 skipped`. The audit-worktree `tools/dev.py check` reported **2,689 passed, 2 skipped**, with **100.00% statement + branch coverage**. These figures belong to that earlier checkout, not the current upgrade worktree. See the [API audit report (Vietnamese)](https://ifprogod.github.io/gofile-tool/reference/gofile_api_audit/).

**Separate unreleased upgrade worktree (local verification, `2026-12-19`):** `tools/dev.py check` passed on Python 3.13 with **100% statement/branch coverage** (the exact pass count is checkout-specific — measure with `pytest --collect-only`); the full test suite was recorded passing on Linux/Python 3.11, 3.12, 3.13 and 3.14.

**Independent re-verification (`2026-12-20`):** a fresh audit session re-ran `tools/dev.py check` on Python 3.13 with **100.00% statement/branch coverage** and zero failures, rebuilt the wheel twice with byte-identical hashes (`SOURCE_DATE_EPOCH`), regenerated the CycloneDX SBOM with `cyclonedx-bom==8.0.1`, passed `twine check --strict`, scanned all `161` commits with gitleaks (0 findings), ran pip-audit over `97` packages (0 CVEs), and fuzzed `106` malformed CLI inputs (0 crashes, deadline enforcement verified). Hosted CI, Python 3.11/3.12/3.14 runs and live Gofile calls were not executed in that session. Wheel/sdist builds, artifact hygiene, `twine check`, two-build normalized parity, both lockfile dry-runs, clean-wheel smoke tests, CycloneDX SBOM generation, checksum verification, documentation checks and the static web build also passed. Unsigned provenance awaits a committed source tree so it can truthfully identify the release commit; hosted CI, signed attestation, live Gofile/account verification and publication were not run.

## 1. Executed evidence classes (baseline + audit worktree)

| Class | Scope and verification method |
|---|---|
| **Static type, lint, security, and docs gate** | `ruff check` and `ruff format --check` over `src tests tools examples typings`; `mypy --strict` across all `244` runtime modules, `tools`, `examples`, and `tests/fixtures/service.py`; `bandit -r src/gofile_tool`; `build_pypi_description.py --check`; `generate_cli_reference.py --check`; `check_docs.py` (Bash syntax, `gft` CLI grammar, Python AST, JSON syntax, local links and anchors across all `39` Markdown files); `audit_project_structure.py`. |
| **Offline unit, integration, property, and security suite** | Latest audit-worktree run: `2,689 passed, 2 skipped`; deterministic tests exercise loopback HTTP/Range/proxy fixtures, POSIX symlink/hardlink race harnesses, `SafeTarExtractor` adversarial tarballs, `GFTENC01`/`GFTENC02`/`GFTENC03` ciphertext bit-flip and truncation tests, `SQLiteJournal` WAL and `reconcile` crash states, `gft skill check/install`, and real `stdio` MCP client sessions. Statement + branch coverage gate: `100%`. |
| **Repository layout contract** | `tests/contract/layout/` pins the exact membership of every `tests/` group, the package chain, descriptive file names, the mirror of `tests/unit/` against `src/gofile_tool/`, the anchored `tools/` paths, the docs tree, the byte-identical mirror of `skills/gofile-tool/` and `src/gofile_tool/skill/`, and the absence of any pre-`0.2.3 beta thử nghiệm 5` path; `docs/development/layout-map.md` maps every changed path. |
| **Release artifact contract** | `tests/contract/release/` checks package version, version sync, artifact hygiene, provenance, SBOM, reproducible sdist, and supply-chain pins; `.github/workflows/release.yml` builds twice from `git archive HEAD` and requires byte-for-byte parity. |
| **Optional real `git lfs` agent integration** | `tests/unit/integrations/test_git_lfs_real_agent.py` drives `git lfs push` and `git lfs pull` against the `gft git-lfs` custom transfer agent with a file-backed service double (no network, no Gofile account); it skips unless `git-lfs` is on `PATH` or `GFT_TEST_GIT_LFS` points at the binary. |
| **Live Gofile.io E2E verification (Linux, Python 3.13)** | Recorded `2026-12-02` against production `api.gofile.io`, `gofile.io/js/wt.obf.js`, and `upload*.gofile.io`: `QuickJSTokenProvider` (`~443–472 ms` cold live fetch + eval), `TokenPool` multi-account `quota`, zero-disk `stream-upload` → `stream-download` pipe MD5/SHA-256 parity, `GFTENC01` encrypted `archive-upload` → `SafeTarExtractor` `archive-download`, zero-disk `_SliceStream` `pack-upload` → segmented `pack-download`, four-mode `sync` (`push`, `--mirror --yes`, `--bidirectional`), and full remote fixture cleanup. These are observations of the upstream service on that date, not guarantees. |

**Forward-dated QuickJS timing claim (`2026-12-12`, 7 runs; not verifiable as of `2026-12-04`).** Fetching `wt.obf.js` (`35,321` bytes) took a median `127.5 ms`, evaluating it in QuickJS a median `83.8 ms`, and one cold `get()` a median `211 ms`. The guides quote the `~80 ms` evaluation figure; the website token is then cached for up to `10` minutes per process. The fetch is network-bound, so the cold total varies: the `2026-12-02` live run recorded `~443–472 ms`.

**Forward-dated live Gofile.io claim (recorded `2026-12-13`; not evidence available as of `2026-12-04`).** An `81`-step `gft` CLI run
against the production service (fresh guest accounts, every created folder deleted) covered guest
`search`/`copy`/`move` (`ACCESS_DENIED` on `401 error-notPremium`), same-name `COLLISION`, `gft check
-x` without an account token (`AUTH_REQUIRED`), and `gft public` on a file whose parent folder stayed
private (download by another account `ACCESS_DENIED`). Two paced SDK probes the same day (`5 s`
between calls, a second guest account as the reader) measured the visibility matrix: a private folder
and a public file inside a private folder are refused; publishing the parent folder makes the file
readable and downloadable; a file that was never published, or was made private again, is still
readable and downloadable while its parent folder is public; and `upload --public` into a private
nested folder publishes both the file and its parent. These are observations of the upstream service
on that date, not guarantees.

## 2. Explicit non-claims and platform boundaries

- Linux validation and mocked Windows/macOS unit adapters do **not** replace native hosted macOS CI runs (`.github/workflows/tests.yml` matrix and `tools/quality/run_python_matrix.py`); Windows is not in the matrix and is not supported yet.
- `QuickJSTokenProvider` removes browser dependencies for `websiteToken` generation, while `--auth-mode browser` still depends on host Chromium libraries and container user-namespace/seccomp support (`docker/README.md`).
- Upstream Gofile endpoints `/contents/restore` (HTTP `404`) and `/contents/recycle` (HTTP `400`) were unavailable in the recorded live audit; they remain experimental and emit explicit warnings.
- The `100 GB / 30 days` figure in `gft quota` is a reference value observed for the free tier, not a service commitment.
- `release_provenance.py` and `environment_evidence.py` produce local, unsigned records; they are not attestations.
- Always retain build commit hashes, wheel/sdist SHA-256 digests, and test logs outside the packaged wheel when publishing a release (`releasing.md`).
