# Testing, coverage, static analysis, and benchmarks (`0.2.8` release line + main-line PRs)

Run the full contributor quality gate with `python tools/dev.py check` (see [developer workflow](workflow.md)). `0.2.8` is the latest release; `main` has since absorbed the accuracy, i18n-coverage and streaming PRs (#142–#180, see the CHANGELOG `0.2.8` section). Historical `0.2.4` figures quoted elsewhere are baseline records, not current gate results — re-measure on this checkout.

## 1. Offline test suite and static gates

```bash
python -m pip install -e '.[dev,all]'  # every runtime extra the suite exercises, as in CI
python -m pytest -q
python -m pytest --cov=gofile_tool --cov-branch --cov-fail-under=100 --cov-report=term-missing
python -m ruff check src tests tools examples typings
python -m ruff format --check src tests tools examples typings
MYPYPATH=src:typings python -m mypy --strict src/gofile_tool
MYPYPATH=src:typings python -m mypy --strict --explicit-package-bases tools examples
MYPYPATH=src:typings python -m mypy --strict tests/fixtures/service.py
python -m bandit -r src/gofile_tool -q
python tools/quality/check_docs.py
python tools/quality/check_site_stats.py
```

The deployed site itself is checked by a separate, opt-in crawl: `python tools/quality/check_links.py` walks the published sitemap and every link on it (`.github/workflows/check-links.yml` runs the same command on `workflow_dispatch` and every Monday at 04:00 UTC, so link rot that arrives from outside the repository is still caught). It needs network access, so it is deliberately **not** part of `tools/dev.py check`. Links documented as dead in `tools/quality/link-ignore.txt` are reported as `external.ignored` instead of failing the run.

The `0.2.4` baseline run collected `3,095` tests in `318` test modules at checkout `9971cb6` (2026-12-19) in the verified Python 3.13 Linux environment (`3,093` passed; `2` skipped because `git-lfs` was unavailable); the `v0.2.4` tag itself (`8cfc719`, 2026-12-14) collected `2,612` tests in `292` modules — the two counts come from different checkouts and must not be mixed. On the upgrade working tree (now released as `0.2.5`), the full gate passed with statement and branch coverage both `100%` on Python 3.13; test counts grow per commit, so re-measure with `pytest --collect-only`. Full test runs also passed on Python 3.11, 3.12, 3.13, and 3.14. These counts are checkout-specific, not a release guarantee. The suite requires **zero** network access and **zero** live Gofile accounts. `tools/dev.py check` runs the gates in the order `lint`, `format-check`, `types`, `security`, `complexity`, `docs`, `test`; coverage fails below `100%` statement + branch coverage, and the `complexity` gate fails when the cyclomatic-complexity ratchet in `tools/quality/complexity_gate.py` rises above its recorded baseline.

`typings/requests_toolbelt/` supplies stubs for the upstream package that ships no typing metadata. `mypy --strict src/gofile_tool` covers all `280` runtime modules in the current upgrade checkout; `tools`, `examples`, and `tests/fixtures/service.py` are checked separately. The detailed console log for the latest upgrade gate was not retained in the repository; the checkout-specific summary above records its scope and result.

## 2. Test groups

| Group | Modules | What it covers |
|---|---|---|
| `tests/unit/` | `277` | Mirrors `src/gofile_tool/` package by package |
| `tests/contract/` | `33` | Repository contracts: `docs` (7), `layout` (2), `release` (7), `security` (3), `tooling` (14) |
| `tests/security/` | `21` | Adversarial and property-based tests |
| `tests/integration/` | `14` | Process, wire, benchmark, and MCP session tests |
| **Total** | **`345`** | Plus `tests/conftest.py`, `tests/fixtures/`, and `tests/support/` |

### 2.1. `tests/unit/`

`tests/unit/<package>/` mirrors the runtime package layout: `api`, `authentication`, `cli` (+ `engine`, `presentation`, `supervisor`), `client`, `controlplane`, `filesystem` (+ `store`), `gateways`, `i18n`, `integrations` (+ `mcp`), `jobs`, `observability`, `plugins`, `skill`, `storage`, `transfers` (+ `download`, `pack`, `upload`), `webui`, and root-level `test_<module>.py` for the top-level `async_client`, `diagnostics`, `hardening`, and package modules.

Release-gate coverage for the `0.2.3 beta thử nghiệm` upgrades sits with the feature it covers:

- `authentication/test_token_providers.py`, `QuickJSTokenProvider` `64 MiB` sandbox / `8 MiB` script ceiling, `TokenPool` `429` rotation, pooled `quota`.
- `api/test_transport_connection_pool.py`, `HTTPAdapter(64, 1024)` pooling.
- `transfers/download/test_segmented_range_download.py`, `1..128` HTTP `Range` segments.
- `jobs/test_journal_parallel_and_reconcile.py`, `SQLiteJournal` WAL, `reconcile_upload_job`, parallel `queue drain --jobs`.
- `transfers/test_crypto_streaming_roundtrip.py`, `GFTENC01` tamper and truncation.
- `transfers/test_pack_roundtrip.py`, zero-disk `_SliceStream`.
- `transfers/test_archive_roundtrip.py`, `SafeTarExtractor`.
- `transfers/test_stream_roundtrip.py`, supervisor binary pipes.
- `transfers/test_sync_modes.py`, four-mode `sync`.
- `client/test_dedup_and_clone_methods.py` and `cli/test_dedup_clone_cli_guards.py`, `dedup`, `clone`.
- `skill/test_skill_install_and_scripts.py`, `gft skill`.
- `client/test_progress_callback.py`, byte-level progress.
- `integrations/mcp/`, the `gft-mcp` tools, scopes, resources, and launcher policy.

### 2.2. `tests/contract/`

- `docs/`, link and anchor integrity, README table-of-contents agreement, parseable examples, the limits reference, PyPI badge links, and the type-docs scope.
- `layout/`, exact membership of every test group, the package chain, descriptive file names, the mirror of `tests/unit/` against `src/gofile_tool/`, anchored tooling paths, and the bundled-skill mirror.
- `release/`, package version, release artifacts, provenance, SBOM, version sync, reproducible sdist, supply-chain pins.
- `security/`, container security updates, Docker build context, Bandit waivers.
- `tooling/`, CI actions, developer workflow, generated-report hygiene, local profile, maintenance tools, optional-extra import guards, proxy-environment isolation, Python support policy, quality locks, type gate.

### 2.3. Shared harnesses

- `tests/support/`: `ctx_response.py` (response doubles), `download_queue.py` (queue job and child-process barriers), `gateway.py` (HTTP/S3 gateway client), `http.py`, `lfs_agent.py`, `mcp_server.py` (offline MCP server), `pack_manifest.py`, `repo_client.py`, `webdav.py` (in-memory WebDAV session).
- `tests/fixtures/service.py` and `tests/fixtures/proxy.py`: loopback Gofile API/storage simulator (HTTP `Range` `206`, pagination, rate limits, Premium and password gates) and loopback HTTP/SOCKS5 proxies.

### 2.4. `tests/security/`

POSIX parent/leaf symlink swap attacks and store mode semantics, `docker/seccomp-chromium.json` syscall invariants, download argument preflight and validation budgets, queue hardening, crash consistency, and process isolation, recovery/deadline/journal policy, resume preflight, storage chaos and security, token-export safety, Windows Unicode and device names, local diagnostics, numeric configuration, and Hypothesis property-based fuzzing (`test_properties.py`: five derandomized properties, `250–400` examples each, `1,600` generated cases per run).

### 2.5. `tests/integration/`

CLI watchdog and native process-tree termination, `SIGTERM` cleanup, broken-pipe behaviour, HTTP and management wire contracts, upload-tree HTTP, the simulator, local and streaming benchmarks, the live-smoke contract, and real stdio MCP client-server sessions.

## 3. Local loopback and multi-GiB streaming benchmarks

```bash
python -m tools.quality.benchmark_local_download --multipliers 10 100 1000 --repetitions 3
mkdir -p /var/tmp/stream-fixture
python -m tools.quality.benchmark_streaming --bytes 2147483649 --segments 1 --work-root /var/tmp/stream-fixture
# Compare Range concurrency at the same size/host; keep runs sequential to avoid contention.
for n in 1 2 4 8; do
  python -m tools.quality.benchmark_streaming --bytes 1073741824 --segments "$n" --work-root /var/tmp/stream-fixture
done
```

`benchmark_streaming --segments` accepts `1..128` and exercises real HTTP `Range` requests against a threaded, synthetic loopback fixture; it verifies provider MD5 and an independent SHA-256. Choose a `--work-root` on a filesystem with sufficient free space (`>= 3 GiB` for the `2 GiB + 1` test, `>= 4.25 GiB` for the maximum 4 GiB test; avoid small RAM-backed `/tmp` tmpfs mounts). These are **local harness measurements, not Gofile service or Internet benchmarks**; disk/cache, CPU, TLS, CDN region, ISP, and Premium tier differ. `tools/quality/profile_local_download.py`, `streaming_fixture.py`, and `environment_evidence.py` support the same measurements.

`benchmark_rate` pins the `--limit-rate` promise (analysis item 4.4): a loopback download runs under a low ceiling and the harness asserts that **no full one-second wall-clock window carries more than `rate × 1.2` bytes** — the overshoot guard. It exits non-zero on a violation, so it doubles as a regression check:

```bash
python -m tools.quality.benchmark_rate --rate 524288 --repetitions 3
```

Sample run (2026-12-23, this workspace; `--rate 512 KiB/s`, 2,228,224-byte payload): every repetition peaked at exactly `524,288 bytes` per window (**1.00× the ceiling**) with averages `514,831–516,429 B/s` (about 98.3% of the ceiling) over `4.32 s` each; report `ok: true`, `violations: []`. Like every harness here, these are **local observations, not a Gofile or Internet benchmark**.

## 4. Optional real `git lfs` integration

`tests/unit/integrations/test_git_lfs_real_agent.py` drives the `gft git-lfs` custom transfer agent with the real `git lfs` binary (no network, no Gofile account: a file-backed service double stands in for the API). It covers `git lfs push` (objects sharded under `<folder>/<oid[:2]>/<oid>` with exact bytes), `git lfs pull` in a fresh clone (byte-identical restore), and the failure path (a missing object makes `git lfs pull` exit non-zero with the agent's error while other objects still restore). The tests skip unless `git-lfs` is on `PATH`; point `GFT_TEST_GIT_LFS` at an executable to run them when it is not:

```bash
GFT_TEST_GIT_LFS=/opt/git-lfs/bin/git-lfs python -m pytest -q tests/unit/integrations/test_git_lfs_real_agent.py
```

## 5. Opt-in live service verification

Live Gofile.io E2E smoke harnesses create and clean up isolated guest/owned test fixtures and must only be run with explicit operator consent. The management, MCP, and upload-job harnesses refuse to start without `--allow-remote-mutations`:

```bash
python tools/smoke/validate_live_transfers.py --target https://gofile.io/d/CODE
python tools/smoke/validate_live_transfers.py --target https://gofile.io/d/CODE --allow-remote-mutations
python tools/smoke/validate_live_management.py --allow-remote-mutations
python tools/smoke/validate_live_mcp.py --allow-remote-mutations
python tools/smoke/validate_live_upload_jobs.py --allow-remote-mutations
```

Each harness writes a JSON report to its `--output` path (default under `reports/`). Live runs are never part of `tools/dev.py check`.

### 5.1 Upstream drift detector (`validate_live_cycle.py`, issue #134)

`tools/smoke/validate_live_cycle.py` is the periodic upstream check: it runs the shortest cycle that notices a moved route or renamed field — `account` → `upload` → `info` → `download` → `verify` (SHA-256 of the downloaded bytes) → `quota` → `delete` — against a throwaway guest fixture, touching only the file it created. Five API calls per run keep the per-IP rate limit out of reach, and the client still backs off on `error-rateLimit` before the run fails.

```bash
# Rehearse the sequence without any network access (prints the plan and exits):
python tools/smoke/validate_live_cycle.py --plan

# Full cycle with a guest-scoped token from the environment:
GOFILE_SMOKE_TOKEN=... python tools/smoke/validate_live_cycle.py --allow-remote-mutations

# Same cycle, but mint a throwaway guest account instead of using a stored token:
python tools/smoke/validate_live_cycle.py --allow-remote-mutations --new-account
```

The JSON report records per-step status and latency, the upload/download/verify digests, and `website_script_sha256`, so two runs can be diffed to see which step moved. `.github/workflows/smoke-live.yml` runs the same command on `workflow_dispatch` with the `GOFILE_SMOKE_TOKEN` secret (never on `push` or `pull_request`), fails loudly on the first broken step, and uploads the report as an artifact; run it without a secret by ticking `new_account`, or restrict it to the account/quota endpoints with `skip_upload`.
