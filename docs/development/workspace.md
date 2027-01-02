# Workspace layout and artifact hygiene (`0.2.8`)

The PyPI distribution is `gofile-tool`, the Python package is `gofile_tool`, CLI entrypoints are `gft` / `gofile-tool` / `gf` / `gft-check-downloads`, the MCP server is `gft-mcp`, and the bundled official Agent Skill lives in both `skills/gofile-tool/` (repo-root discovery) and `src/gofile_tool/skill/` (wheel/sdist resource for `gft skill`).

## 1. Repository layout

- `src/gofile_tool/`: `280` strictly typed runtime modules (`235` modules plus `45` package `__init__.py` files), `schema.json`, `py.typed`, and the `skill/` bundled Agent Skill assets.

  ```text
  src/gofile_tool/
  ├── __init__.py __main__.py async_client.py core.py diagnostics.py errors.py extraction_hardening.py
  ├── api/            # contents/, transport/, dedup.py, management.py, network_probe.py, quota.py
  ├── authentication/ # browser.py, keyring_store.py, provider.py, quickjs_provider.py, token_file.py, token_pool.py
  ├── cli/            # parser/, engine/, supervisor/, extended_commands/, command_handlers/, command_help/, profiles/
  ├── client/         # content.py, jobs.py, pack.py, protocol.py, repo.py, sync.py
  ├── controlplane/   # audit.py and the principals store
  ├── filesystem/     # locks.py, paths.py, publish.py, source.py, store/
  ├── gateways/       # dav.py, http_errors.py, http_ranges.py, http_stream.py, webdav.py, xml_codec.py, s3/
  ├── i18n/           # catalog.py, segments.py
  ├── integrations/   # git_lfs.py, mcp/ (launcher, policy, scopes, execution, server/)
  ├── jobs/           # journal/, download_queue/, temp_downloads/, backup_spec/, lifecycle.py, reconcile.py, scheduler.py, watcher.py, webhooks.py
  ├── observability/  # metrics, JSON events, Prometheus export
  ├── plugins/        # sdk.py
  ├── skill/          # SKILL.md, references/, scripts/
  ├── storage/        # base.py, local.py, s3.py, sftp.py, webdav.py
  ├── transfers/      # archive/, crypto/, download_worker/, envelope/, pack/, repo/, sync/, upload_tree/
  └── webui/          # loopback web console
  ```

- `skills/gofile-tool/`: repository-level Agent Skill (`SKILL.md`, `references/limits-and-contracts.md`, `scripts/*.py`) mirrored byte-for-byte with `src/gofile_tool/skill/`.
- `tests/`: `346` test modules in four groups, plus shared harnesses.

  ```text
  tests/
  ├── conftest.py                 # shared fixtures; every directory is a package
  ├── contract/                   # 31 repository contracts
  │   ├── docs/                   #   6  documentation links, anchors, examples, limits, badges, type scope
  │   ├── layout/                 #   2  this layout and the skill mirror, enforced as tests
  │   ├── release/                #   7  artifacts, provenance, SBOM, version sync, reproducible sdist, pins
  │   ├── security/               #   3  container, Docker context, Bandit waivers
  │   └── tooling/                #  13  task runner, CI actions, locks, type gate, optional-extra guards, reports
  ├── unit/                       # 275 modules mirroring src/gofile_tool/
  │   ├── api/ authentication/ client/ controlplane/ gateways/ i18n/
  │   ├── cli/ (+ engine/ presentation/ supervisor/)
  │   ├── filesystem/ (+ store/)  integrations/ (+ mcp/)
  │   ├── jobs/ observability/ plugins/ skill/ storage/ webui/
  │   ├── transfers/ (+ download/ pack/ upload/)
  │   └── test_<module>.py        #   top-level async_client, diagnostics, hardening, package
  ├── security/                   # 21 adversarial and property-based tests
  ├── integration/                # 14 process, wire, benchmark, and MCP session tests
  ├── fixtures/                   # service.py, proxy.py
  └── support/                    # ctx_response.py download_queue.py gateway.py http.py lfs_agent.py mcp_server.py pack_manifest.py repo_client.py webdav.py
  ```

- `examples/`: import-safe, strictly typed examples (`cli_download.py`, `python_client.py`, `sdk_v2_workflows.py`).
- `tools/`: `dev.py` task runner, `tools/quality/` (`audit_project_structure.py`, `benchmark_rate.py`, `benchmark_local_download.py`, `benchmark_mcp_local.py`, `benchmark_streaming.py`, `build_mcp_bundle.py`, `build_pypi_description.py`, `check_doc_parity.py`, `check_docs.py`, `check_i18n_coverage.py`, `check_links.py` (deployed-site crawl, run by `.github/workflows/check-links.yml`), `check_release_artifacts.py`, `check_site_stats.py`, `complexity_gate.py`, `doc_rules.py`, `environment_evidence.py`, `generate_cli_reference.py` (with the `cli_help_vi.json` Vietnamese wording it renders from), `profile_local_download.py`, `release_provenance.py`, `reproducible_sdist.py`, `run_python_matrix.py`, `scan_doc_pairs.py`, `scan_vi_cli_reference.py`, `score_mcp_surface.py`, `streaming_fixture.py`), and `tools/smoke/` opt-in live harnesses (`validate_live_cycle.py`, `validate_live_management.py`, `validate_live_mcp.py`, `validate_live_transfers.py`, `validate_live_upload_jobs.py`). The `tools/dev.py` and `tools/quality/` paths are anchors: they never move.
- `typings/requests_toolbelt/`: stubs for the upstream package that ships no typing metadata.
- `docs/`: the bilingual pairs `README.md` / `README.vi.md` and `ROADMAP.md` / `ROADMAP.vi.md`, `index.md` / `index.vi.md` (superseded on the site by the hand-written landing pages), `PYPI_OVERVIEW.md`, `PYPI_DESCRIPTION.md`, `llms.txt`, `robots.txt`, `assets/*`, `guides/*` (including `operations-and-queue.md`), `reference/*`, `development/*` (including `layout-map.md`), `ecosystem/*`, plus the repo-only `blog/` and `tutorials/` (committed to the project docs but never published to the site).
- `docker/` and `constraints/`: `seccomp-chromium.json`, `docker/README.md`, and hash-pinned Linux constraint files (`quality-py313-linux`, `release-py313-linux`).
- `web/`: the Astro/Starlight documentation site (`astro.config.mjs` with the sidebar, `scripts/sync-docs.mjs` which generates `src/content/docs/` from `docs/`, `scripts/check-routes.mjs` and `scripts/verify-built-redirects.mjs` route guards, `src/landing/` hand-written landing pages). `src/content/docs/` and `public/assets/` are generated output: never edit them by hand, run `npm run sync` inside `web/` instead. The site is built and deployed to GitHub Pages by `.github/workflows/static.yml` on every push to `main`.
- `.github/workflows/`: `ci.yml` (tests and quality gates), `docker-validation.yml`, `smoke.yml`, `smoke-live.yml`, `release.yml`, `attach-release-assets.yml`, `docker-publish.yml`, `check-links.yml`, `pr-agent.yml` (the pull-request reviewer), `dependency-review.yml` (a dependency diff that adds a `high` advisory fails the pull request), `image-scan.yml` (`trivy` on the image the release publishes), `scorecard.yml` (OpenSSF Scorecard, weekly), `workflow-audit.yml` (`zizmor` on the workflow files themselves) and `static.yml` (builds `web/` and deploys the documentation site to GitHub Pages). `docs/development/free-automation` lists all of them with their triggers.

## 2. Layout contract and path map

`tests/contract/layout/` is the executable form of this section: it pins the exact membership of
every group, the package chain, descriptive file names, the mirror of `tests/unit/` against
`src/gofile_tool/`, the anchored tooling paths, the docs tree, and the absence of any
pre-`0.2.3 beta thử nghiệm 5` path.

| Before `0.2.3 beta thử nghiệm 5` | Since `0.2.3 beta thử nghiệm 5` |
|---|---|
| `tests/test_*.py` (`4` files) | `tests/contract/{docs,security,tooling}/` |
| `tests/unit/test_*.py` (`125` files, flat) | `tests/unit/<package>/`, `tests/contract/` |
| `tests/unit/test_v050_audit_n13_followups.py` | `tests/unit/controlplane/`, `tests/unit/integrations/mcp/` (split by module) |
| `tests/platform/test_windows_adapters_fake.py` | `tests/unit/filesystem/`, `tests/unit/cli/supervisor/` (split by module) |
| `docs/OPERATIONS_AND_QUEUE.md` | `docs/guides/operations-and-queue.md` |

The complete old → new table for every changed path is in [layout-map.md](layout-map.md). Test
modules are internal, so there is no shim at an old path: a stale reference fails at import.
The `13` cross-package suites of `0.2.3 beta thử nghiệm 5` (`tests/regression/`) and the multi-theme unit suites were
split by package afterwards; section 4 of the map lists every split.

## 3. Artifact hygiene and clean snapshot rules

```bash
python tools/quality/audit_project_structure.py
python tools/quality/check_release_artifacts.py --artifacts dist
```

- Keep virtualenvs, large streaming benchmark workspaces, and temporary build outputs outside tracked source trees (for example `/var/tmp` in ephemeral sandboxes) and remove transient `src/*.egg-info` / `build/` / `dist/` directories when finished inspecting artifacts.
- Never commit `.token`, `.tokens`, `.gftenc`, raw `state.part.json` / `state.sqlite3` upload journals, or downloaded payloads.
- Runtime POSIX locks default to `{tempdir}/gft-locks-{uid}` (`0700`) so working directories remain completely free of `.gft-lock-*` sidecars; `gft clean-locks` prunes unheld lock files.
- Generated reports and live-smoke outputs belong under `reports/` and are not part of the distribution.
