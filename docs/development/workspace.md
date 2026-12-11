# Workspace layout and artifact hygiene (`0.2.3`)

The PyPI distribution is `gofile-tool`, the Python package is `gofile_tool`, CLI entrypoints are `gft` / `gofile-tool` / `gf` / `gft-check-downloads`, the MCP server is `gft-mcp`, and the bundled official Agent Skill lives in both `skills/gofile-tool/` (repo root discovery) and `src/gofile_tool/skill/` (wheel/sdist resource for `gft skill`).

## 1. Repository Layout

- `src/gofile_tool/`: `112` strictly typed runtime modules, `schema.json`, `py.typed`, and `skill/` bundled Agent Skill assets.
- `skills/gofile-tool/`: repository-level Agent Skill (`SKILL.md`, `references/limits-and-contracts.md`, `scripts/*.py`) mirrored with `src/gofile_tool/skill/`.
- `tests/`: `273` test modules in four groups, plus shared harnesses.

  ```text
  tests/
  ├── conftest.py                 # shared fixtures; every directory is a package
  ├── contract/                   # 27 repository contracts
  │   ├── docs/                   #   5  documentation links, anchors, examples
  │   ├── layout/                 #   2  this layout, enforced as a test
  │   ├── release/                #   7  artifacts, provenance, SBOM, version sync
  │   ├── security/               #   3  container, Docker context, Bandit waivers
  │   └── tooling/                #  10  task runner, pins, type gate, optional-extra guards, reports
  ├── unit/                       # 216 modules mirroring src/gofile_tool/
  │   ├── api/ authentication/ client/ controlplane/ gateways/
  │   ├── cli/ (+ engine/ presentation/ supervisor/)
  │   ├── filesystem/ (+ store/)  integrations/ (+ mcp/)
  │   ├── jobs/ observability/ plugins/ skill/ storage/ webui/
  │   ├── transfers/ (+ download/ pack/ upload/)
  │   └── test_<module>.py        #   top-level async_client, diagnostics, hardening, i18n, __init__
  ├── security/                   # 18 adversarial and property-based tests
  ├── integration/                # 12 process, wire, and MCP session tests
  ├── fixtures/                   # service.py, proxy.py
  └── support/                    # ctx_response.py gateway.py http.py lfs_agent.py pack_manifest.py repo_client.py
  ```

- `examples/`: import-safe, strictly typed examples (`cli_download.py`, `python_client.py`, `sdk_v2_workflows.py`).
- `tools/`: `dev.py` task runner, `tools/quality/` (`check_docs.py`, `build_pypi_description.py`, `generate_cli_reference.py`, `audit_project_structure.py`, `check_release_artifacts.py`, `reproducible_sdist.py`, benchmarks), and `tools/smoke/` opt-in live harnesses. These paths are anchors: they never move.
- `docs/`: `README.md`, `PYPI_OVERVIEW.md`, `PYPI_DESCRIPTION.md`, `assets/*`, `guides/*` (including `operations-and-queue.en.md`), `reference/*`, and `development/*` (including `layout-map.md`).
- `docker/` & `constraints/`: `seccomp-chromium.json`, `docker/README.md`, and hash-pinned Linux constraint files.

## 2. Layout Contract & Path Map

`tests/contract/layout/` is the executable form of this section: it pins the exact membership of
every group, the package chain, descriptive file names, the mirror of `tests/unit/` against
`src/gofile_tool/`, the anchored tooling paths, and the absence of any pre-`0.2.3 beta thử nghiệm 5` path.

| Before `0.2.3 beta thử nghiệm 5` | Since `0.2.3 beta thử nghiệm 5` |
|---|---|
| `tests/test_*.py` (`4` files) | `tests/contract/{docs,security,tooling}/` |
| `tests/unit/test_*.py` (`125` files, flat) | `tests/unit/<package>/` (`216`), `tests/contract/` (`27`) |
| `tests/unit/test_v050_audit_n13_followups.py` | `tests/unit/controlplane/`, `tests/unit/integrations/mcp/` (split by module) |
| `tests/platform/test_windows_adapters_fake.py` | `tests/unit/filesystem/`, `tests/unit/cli/supervisor/` (split by module) |
| `docs/OPERATIONS_AND_QUEUE.md` | `docs/guides/operations-and-queue.en.md` |

The complete old → new table for every changed path is in [layout-map.md](layout-map.md). Test
modules are internal, so there is no shim at an old path: a stale reference fails at import.
The `13` cross-package suites of `0.2.3 beta thử nghiệm 5` (`tests/regression/`) and the multi-theme unit suites were
split by package afterwards; section 4 of the map lists every split.

## 3. Artifact Hygiene & Clean Snapshot Rules

```bash
python tools/quality/audit_project_structure.py
python tools/quality/check_release_artifacts.py --artifacts dist
```

- Keep virtualenvs, large streaming benchmark workspaces, and temporary build outputs outside tracked source trees (e.g., `/var/tmp` in ephemeral sandboxes) and remove transient `src/*.egg-info` / `build/` / `dist/` directories when finished inspecting artifacts.
- Never commit `.token`, `.tokens`, `.gftenc`, raw `state.part.json` / `state.sqlite3` upload journals, or downloaded payloads.
- Runtime POSIX locks default to `/tmp/gft-locks-{uid}` (`0700`) so working directories remain completely free of `.gft-lock-*` sidecars.
