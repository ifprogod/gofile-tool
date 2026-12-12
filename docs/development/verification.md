# Verification scope and evidence classes (`0.2.3`)

This document defines what each validation gate in `gofile-tool 0.2.3` proves and how to reproduce it cleanly. Claims are separated into offline evidence that anyone can rerun and recorded live observations that depend on the upstream service.

## 1. Executed evidence classes in `0.2.3`

| Class | Scope and verification method |
|---|---|
| **Static type, lint, security, and docs gate** | `ruff check` and `ruff format --check` over `src tests tools examples typings`; `mypy --strict` across all `241` runtime modules, `tools`, `examples`, and `tests/fixtures/service.py`; `bandit -r src/gofile_tool`; `build_pypi_description.py --check`; `generate_cli_reference.py --check`; `check_docs.py` (Bash syntax, `gft` CLI grammar, Python AST, JSON syntax, local links and anchors across all `36` Markdown files); `audit_project_structure.py`. |
| **Offline unit, integration, property, and security suite** | `2,538` collected deterministic offline tests against loopback HTTP/Range/proxy fixtures, POSIX symlink/hardlink race harnesses, `SafeTarExtractor` adversarial tarballs, `GFTENC01`/`GFTENC02`/`GFTENC03` ciphertext bit-flip and truncation tests, `SQLiteJournal` WAL and `reconcile` crash states, `gft skill check/install`, and real `stdio` MCP client sessions. Statement + branch coverage gate: `100%`. |
| **Repository layout contract** | `tests/contract/layout/` pins the exact membership of every `tests/` group, the package chain, descriptive file names, the mirror of `tests/unit/` against `src/gofile_tool/`, the anchored `tools/` paths, the docs tree, the byte-identical mirror of `skills/gofile-tool/` and `src/gofile_tool/skill/`, and the absence of any pre-`0.2.3 beta thử nghiệm 5` path; `docs/development/layout-map.md` maps every changed path. |
| **Release artifact contract** | `tests/contract/release/` checks package version, version sync, artifact hygiene, provenance, SBOM, reproducible sdist, and supply-chain pins; `.github/workflows/release-check.yml` builds twice from `git archive HEAD` and requires byte-for-byte parity. |
| **Optional real `git lfs` agent integration** | `tests/unit/integrations/test_git_lfs_real_agent.py` drives `git lfs push` and `git lfs pull` against the `gft git-lfs` custom transfer agent with a file-backed service double (no network, no Gofile account); it skips unless `git-lfs` is on `PATH` or `GFT_TEST_GIT_LFS` points at the binary. |
| **Live Gofile.io E2E verification (Linux, Python 3.13)** | Recorded `2026-12-02` against production `api.gofile.io`, `gofile.io/js/wt.obf.js`, and `upload*.gofile.io`: `QuickJSTokenProvider` (`~443–472 ms` cold live fetch + eval), `TokenPool` multi-account `quota`, zero-disk `stream-upload` → `stream-download` pipe MD5/SHA-256 parity, `GFTENC01` encrypted `archive-upload` → `SafeTarExtractor` `archive-download`, zero-disk `_SliceStream` `pack-upload` → segmented `pack-download`, four-mode `sync` (`push`, `--mirror --yes`, `--bidirectional`), and full remote fixture cleanup. These are observations of the upstream service on that date, not guarantees. |

**QuickJS timing (re-measured `2026-12-12`, 7 runs from this checkout).** Fetching `wt.obf.js` (`35,321` bytes) took a median `127.5 ms`, evaluating it in QuickJS a median `83.8 ms`, and one cold `get()` a median `211 ms`. The guides quote the `~80 ms` evaluation figure; the website token is then cached for up to `10` minutes per process. The fetch is network-bound, so the cold total varies: the `2026-12-02` live run recorded `~443–472 ms`.

## 2. Explicit non-claims and platform boundaries

- Linux validation and mocked Windows/macOS unit adapters do **not** replace native hosted Windows/macOS CI runs (`.github/workflows/tests.yml` matrix and `tools/quality/run_python_matrix.py`).
- `QuickJSTokenProvider` removes browser dependencies for `websiteToken` generation, while `--auth-mode browser` still depends on host Chromium libraries and container user-namespace/seccomp support (`docker/README.md`).
- Upstream Gofile endpoints `/contents/restore` (HTTP `404`) and `/contents/recycle` (HTTP `400`) were unavailable in the recorded live audit; they remain experimental and emit explicit warnings.
- The `100 GB / 30 days` figure in `gft quota` is a reference value observed for the free tier, not a service commitment.
- `release_provenance.py` and `environment_evidence.py` produce local, unsigned records; they are not attestations.
- Always retain build commit hashes, wheel/sdist SHA-256 digests, and test logs outside the packaged wheel when publishing a release (`releasing.md`).
