# Testing, coverage, static analysis, and benchmarks (`0.3.4`)

Run the full contributor quality gate with `python tools/dev.py check` (see [developer workflow](workflow.md)).

## 1. Offline Test Suite & Static Gates

```bash
python -m pip install -e '.[quickjs,crypto,dev,mcp,browser]'
python -m pytest -q
python -m pytest --cov=gofile_tool --cov-branch --cov-report=term-missing
python -m ruff check src tests tools examples typings
python -m ruff format --check src tests tools examples typings
MYPYPATH=src:typings python -m mypy --strict src/gofile_tool
MYPYPATH=src:typings python -m mypy --strict --explicit-package-bases tools examples
python -m bandit -r src/gofile_tool -q
python tools/quality/check_docs.py
```

The default offline suite (`2,478` tests) requires **zero** network access and **zero** live Gofile accounts.

## 2. Test Suites & Failure-Injection Harnesses

- `tests/unit/<package>/` (`96` modules): mirrors `src/gofile_tool/` package by package (`api`, `authentication`, `cli` + `engine`/`presentation`/`supervisor`, `client`, `controlplane`, `filesystem` + `store`, `gateways`, `integrations` + `mcp`, `jobs`, `storage`, `transfers` + `download`/`upload`, `webui`, and `test_i18n.py` for the top-level `i18n` module).
- `tests/contract/` (`25` modules): repository contracts — documentation links and anchors, the layout itself (`layout/`), release artifacts, provenance, SBOM and version sync, container and supply-chain pins, and the developer task runner.
- `tests/regression/test_architecture_upgrades.py`: covers `QuickJSTokenProvider` (`64 MiB` sandbox, `8 MiB` script ceiling), `TokenPool` 429 rotation + pooled `quota`, `HTTPAdapter(64, 1024)` session pooling, `1 MiB` upload streaming, `1..128` HTTP `Range` segmented downloads, `SQLiteJournal` WAL, `reconcile_upload_job`, `GFTENC01` streaming encryption + tamper/truncation detection, zero-disk `_SliceStream` `pack-upload`/`pack-download`, `SafeTarExtractor` `archive-upload`/`archive-download`, `stream-upload`/`stream-download` supervisor binary pipes, 4-mode `sync` (`push`, `--pull`, `--mirror --yes`, `--bidirectional`), `dedup`, `clone`, `gft skill`, `progress_callback`, parallel `queue drain --jobs`, and 8-tool `gft-mcp`.
- `tests/fixtures/service.py` & `tests/fixtures/proxy.py`: loopback Gofile API/storage simulator (including HTTP `Range` `206`, pagination, rate limits, Premium/password gates) and loopback HTTP/SOCKS5 proxies.
- `tests/security/`: POSIX parent/leaf symlink swap attacks, `docker/seccomp-chromium.json` syscall invariants, and Hypothesis property-based fuzzing (`1,100+` generated cases).
- `tests/integration/`: CLI watchdog process-tree termination, wire contracts, and real stdio MCP client-server sessions.

## 3. Local Loopback & Multi-GiB Streaming Benchmarks

```bash
python -m tools.quality.benchmark_local_download --multipliers 10 100 1000 --repetitions 3
mkdir -p /var/tmp/stream-fixture
python -m tools.quality.benchmark_streaming --bytes 2147483649 --work-root /var/tmp/stream-fixture
```

Note: choose a `--work-root` on a filesystem with sufficient free space (`>= 3 GiB` for the `2 GiB + 1` streaming test; avoid small RAM-backed `/tmp` tmpfs mounts).

## 5. Optional Real `git lfs` Integration

`tests/unit/integrations/test_git_lfs_real_agent.py` drives the `gft git-lfs` custom transfer agent with the
real `git lfs` binary (no network, no Gofile account: a file-backed service double stands in for
the API). It covers `git lfs push` (objects sharded under `<folder>/<oid[:2]>/<oid>` with exact
bytes), `git lfs pull` in a fresh clone (byte-identical restore), and the failure path (a missing
object makes `git lfs pull` exit non-zero with the agent's error while other objects still
restore). The tests skip unless `git-lfs` is on `PATH`; point `GFT_TEST_GIT_LFS` at an executable
to run them when it is not:

```bash
GFT_TEST_GIT_LFS=/opt/git-lfs/bin/git-lfs python -m pytest -q tests/unit/integrations/test_git_lfs_real_agent.py
```

## 4. Opt-In Live Service Verification

Live Gofile.io E2E smoke tests create and clean up isolated guest/owned test fixtures and must only be run with explicit operator consent:

```bash
python tools/smoke/validate_live_transfers.py --target https://gofile.io/d/CODE
python tools/smoke/validate_live_transfers.py --target https://gofile.io/d/CODE --allow-remote-mutations
```
