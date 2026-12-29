# Developer workflow (`0.2.6`)

Work inside an isolated virtual environment from the `gofile-tool` checkout root. Every command below is offline unless it says otherwise.

## 1. Environment setup

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[quickjs,crypto,dev,mcp,browser,release]'
```

The test suite exercises every runtime extra, so a contributor environment should install `[dev,all]` (or at least `quickjs`, `crypto`, `mcp`, `browser`, `http2`, `zstd`, `keyring`). The optional-extra import guards in `tests/contract/tooling/` fail when a feature imports a dependency that is not declared.

For the hash-pinned Python 3.13 Linux quality lock:

```bash
python -m pip install --require-hashes -r constraints/quality-py313-linux.txt
python -m pip install -e '.[dev,mcp,browser]' --no-deps --no-build-isolation
```

> [!IMPORTANT]
> `constraints/*.in` files are **pip-compile inputs only**. They contain requirement extras
> (for example `httpx[http2]`) that modern pip rejects when used as constraints
> (`ERROR: Constraints cannot have extras`). Always install from the compiled
> `constraints/*.txt` as shown above; regenerate the `.txt` with `pip-compile --strip-extras`.

## 2. Unified task runner (`tools/dev.py`)

```bash
python tools/dev.py check
python tools/dev.py check --dry-run
```

`tools/dev.py` runs each task with the active interpreter (`sys.executable`), sets `MYPYPATH` to `<root>/src:<root>/typings`, and never installs dependencies, runs live tests, cleans, or publishes. `--dry-run` prints the commands without running them.

| Task | Commands executed | Writes |
|---|---|---|
| `lint` | `python -m ruff check src tests tools examples typings` | Ruff cache |
| `format-check` | `python -m ruff format --check src tests tools examples typings` | Ruff cache |
| `format` | `python -m ruff format src tests tools examples typings` | Source files |
| `types` | `python -m mypy --strict src/gofile_tool`; `python -m mypy --strict --explicit-package-bases tools examples`; `python -m mypy --strict tests/fixtures/service.py` | Mypy cache |
| `security` | `python -m bandit -r src/gofile_tool -q` | None |
| `complexity` | `python tools/quality/complexity_gate.py` (cyclomatic-complexity ratchet vs recorded baseline) | None |
| `docs` | `tools/quality/build_pypi_description.py --check`; `tools/quality/generate_cli_reference.py --check`; `tools/quality/scan_vi_cli_reference.py`; `tools/quality/scan_doc_pairs.py`; `tools/quality/check_docs.py`; `tools/quality/check_i18n_coverage.py`; `tools/quality/check_site_stats.py`; `tools/quality/audit_project_structure.py` | None |
| `docs-generate` | `tools/quality/build_pypi_description.py`; `tools/quality/generate_cli_reference.py` | `docs/PYPI_DESCRIPTION.md`, `docs/reference/cli-options.md`, `docs/reference/cli-options.vi.md` |
| `test` | `python -m pytest -q --cov=gofile_tool --cov-branch --cov-fail-under=100 --cov-report=term` | Coverage/pytest cache |
| `test-fast` | `python -m pytest -q` | Pytest cache |
| `check` | `lint`, `format-check`, `types`, `security`, `complexity`, `docs`, `test` in that order | All of the above |
| `build` | `python -m build --no-isolation` | `dist/` |

`check` stops at the first failing task. `build` is deliberately separate from `check` and uploads nothing.

## 3. Documentation rules

- `docs/PYPI_DESCRIPTION.md` and `docs/reference/cli-options.md` are generated; never hand-edit them. Edit `docs/PYPI_OVERVIEW.md` or the CLI parser/help tables, then run `python tools/dev.py docs-generate`.
- `tools/quality/check_docs.py` verifies that local links exist and stay inside the repository, that Markdown fragments match headings, that `python`/`json` fences parse, that `bash`/`sh`/`shell` fences pass `bash -n`, and that every `gft …` line passes the CLI grammar.
- `tools/quality/check_i18n_coverage.py` measures the Vietnamese rendering of every runtime error
  message per kind (static and templated) and fails when either share drops below the recorded floor
  (`1.0` today), so a new English message cannot land without its translation.
- `tools/quality/check_site_stats.py` compares every published count with the repository: the four
  landing-page counters and badges, and the same facts quoted in prose in either language
  (catalogued commands, runtime and test modules, the MCP surface, the redirect table, and the
  Vietnamese message coverage). Lines that quote a dated release or a baseline checkout are
  skipped, because they record what was measured then.
- `tools/quality/scan_vi_cli_reference.py` fails when an English-looking help line leaks into `docs/reference/cli-options.vi.md`, or when an option row still carries the positional-argument placeholder (`Tham số vị trí.`), and `tools/quality/scan_doc_pairs.py` fails when a docs file loses its language twin (`.md`+`.vi.md`, or the root `.md`+`.md` convention; the English-only PyPI inputs are allowlisted), so both languages stay complete and paired.
- Documentation contracts in `tests/contract/docs/` pin specific strings: every `_SAFE_API_STATUSES` value in `automation-contract.md`, forbidden stale phrases in `cli.md`, `mcp.md`, and `migration.md`, and the type-scope wording in `testing.md`.
- The README table of contents must match the numbered `## N. ` headings in both READMEs.

## 4. Change checklist

1. Write deterministic offline unit/integration tests first.
2. Implement changes in the owning subsystem while keeping `import gofile_tool` and `import gofile_tool.cli` lazy and network-free.
3. If CLI commands, flags, or Agent Skill files change, update both `src/gofile_tool/skill/` and `skills/gofile-tool/` (the layout contract requires identical names and bytes), run `python tools/dev.py docs-generate`, and verify `gft skill check --json`.
4. If a version changes, update `pyproject.toml`, `src/gofile_tool/__init__.py`, the first `CHANGELOG.md` heading, both READMEs, the PyPI docs, and both `SKILL.md` front matters together.
5. Keep runtime limits documented: add any new ceiling to `docs/reference/limits.md` and its contract test.
6. Run `python tools/dev.py check` before committing or packaging. See [testing](testing.md), [releasing](releasing.md), and [verification](verification.md).
