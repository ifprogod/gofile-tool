# Verification scope and evidence classes (`0.2.3`)

This document defines what each validation gate in `gofile-tool 0.2.3` proves and how to reproduce it cleanly.

## 1. Executed Evidence Classes in `0.2.3`

| Class | Scope & Verification Method |
|---|---|
| **Static Type, Lint, Security & Docs Gate** | `ruff check`, `ruff format --check`, `mypy --strict` across all `112` runtime modules + `tools` + `examples` + `tests/fixtures/service.py`, `bandit -r src/gofile_tool`, `build_pypi_description.py --check`, `generate_cli_reference.py --check`, `check_docs.py` (Bash syntax, `gft` CLI grammar, Python AST, JSON syntax, local links & anchors across all 34 Markdown files), and `audit_project_structure.py`. |
| **Offline Unit, Integration, Property & Security Suite** | `2,400+` deterministic offline tests against loopback HTTP/Range/proxy fixtures, POSIX symlink/hardlink race harnesses, `SafeTarExtractor` adversarial tarballs, `GFTENC01` ciphertext bit-flip/truncation tests, `SQLiteJournal` WAL & `reconcile` crash states, `gft skill check/install`, and real `stdio` MCP client sessions. |
| **Repository Layout Contract** | `tests/contract/layout/` pins the exact membership of every `tests/` group, the package chain, descriptive file names, the mirror of `tests/unit/` against `src/gofile_tool/`, the anchored `tools/` paths, the docs tree, and the absence of any pre-`0.2.3 beta thử nghiệm 5` path; `docs/development/layout-map.md` maps every changed path. |
| **Optional Real `git lfs` Agent Integration** | `tests/unit/integrations/test_git_lfs_real_agent.py` drives `git lfs push` and `git lfs pull` against the `gft git-lfs` custom transfer agent with a file-backed service double (no network, no Gofile account); it skips unless `git-lfs` is on `PATH` or `GFT_TEST_GIT_LFS` points at the binary. |
| **Live Gofile.io E2E Verification (Linux Python 3.13)** | Executed end-to-end against production `api.gofile.io`, `gofile.io/dist/js/wt.obf.js`, and `upload*.gofile.io`: verified `QuickJSTokenProvider` (`~443–472 ms` cold live fetch+eval), `TokenPool` multi-account `quota`, zero-disk `stream-upload` → `stream-download` pipe MD5/SHA-256 parity, `GFTENC01` encrypted `archive-upload` → `SafeTarExtractor` `archive-download`, zero-disk `_SliceStream` `pack-upload` → segmented `pack-download`, 4-mode `sync` (`push`, `--mirror --yes`, `--bidirectional`), and full remote fixture cleanup. |

## 2. Explicit Non-Claims & Platform Boundaries

- Linux validation and mocked Windows/macOS unit adapters do **not** replace native hosted Windows/macOS CI runs (`run_python_matrix.py` / GitHub Actions matrix).
- `QuickJSTokenProvider` removes browser dependencies for `websiteToken` generation, while `--auth-mode browser` still depends on host Chromium libraries and container user-namespace/seccomp support (`docker/README.md`).
- Upstream Gofile endpoints `/contents/restore` (HTTP 404) and `/contents/recycle` (HTTP 400) remain experimental and emit explicit warnings.
- Always retain build commit hashes, wheel/sdist SHA-256 digests, and test logs outside the packaged wheel when publishing a release (`releasing.md`).
