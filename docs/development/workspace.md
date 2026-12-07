# Workspace layout and artifact hygiene (`0.3.3`)

The PyPI distribution is `gofile-tool`, the Python package is `gofile_tool`, CLI entrypoints are `gft` / `gofile-tool` / `gf` / `gft-check-downloads`, the MCP server is `gft-mcp`, and the bundled official Agent Skill lives in both `skills/gofile-tool/` (repo root discovery) and `src/gofile_tool/skill/` (wheel/sdist resource for `gft skill`).

## 1. Repository Layout

- `src/gofile_tool/`: `112` strictly typed runtime modules, `schema.json`, `py.typed`, and `skill/` bundled Agent Skill assets.
- `skills/gofile-tool/`: repository-level Agent Skill (`SKILL.md`, `references/limits-and-contracts.md`, `scripts/*.py`) mirrored with `src/gofile_tool/skill/`.
- `tests/`: `unit/`, `integration/`, `security/`, `platform/`, `fixtures/` (`service.py`, `proxy.py`), and contract tests.
- `examples/`: import-safe, strictly typed examples (`cli_download.py`, `python_client.py`, `sdk_v2_workflows.py`).
- `tools/`: `dev.py` task runner, `tools/quality/` (`check_docs.py`, `build_pypi_description.py`, `generate_cli_reference.py`, `audit_project_structure.py`, `check_release_artifacts.py`, `reproducible_sdist.py`, benchmarks), and `tools/smoke/` opt-in live harnesses.
- `docs/`: `README.md`, `PYPI_OVERVIEW.md`, `PYPI_DESCRIPTION.md`, `OPERATIONS_AND_QUEUE.md`, `guides/*`, `reference/*`, and `development/*`.
- `docker/` & `constraints/`: `seccomp-chromium.json`, `docker/README.md`, and hash-pinned Linux constraint files.

## 2. Artifact Hygiene & Clean Snapshot Rules

```bash
python tools/quality/audit_project_structure.py
python tools/quality/check_release_artifacts.py --artifacts dist
```

- Keep virtualenvs, large streaming benchmark workspaces, and temporary build outputs outside tracked source trees (e.g., `/var/tmp` in ephemeral sandboxes) and remove transient `src/*.egg-info` / `build/` / `dist/` directories when finished inspecting artifacts.
- Never commit `.token`, `.tokens`, `.gftenc`, raw `state.part.json` / `state.sqlite3` upload journals, or downloaded payloads.
- Runtime POSIX locks default to `/tmp/gft-locks-{uid}` (`0700`) so working directories remain completely free of `.gft-lock-*` sidecars.
