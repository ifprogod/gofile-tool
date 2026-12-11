# Developer workflow (`0.2.3`)

Work inside an isolated virtual environment from the `gofile-tool` checkout root.

## 1. Environment Setup

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[quickjs,crypto,dev,mcp,browser,release]'
```

For the hash-pinned Python 3.13 Linux quality lock:

```bash
python -m pip install --require-hashes -r constraints/quality-py313-linux.txt
python -m pip install -e '.[dev,mcp,browser]' --no-deps --no-build-isolation
```

## 2. Unified Task Runner (`tools/dev.py`)

```bash
python tools/dev.py check
python tools/dev.py check --dry-run
```

| Task | Commands Executed | Writes |
|---|---|---|
| `lint` | `ruff check src tests tools examples typings` | Ruff cache |
| `format-check` | `ruff format --check src tests tools examples typings` | Ruff cache |
| `format` | `ruff format src tests tools examples typings` | Source files |
| `types` | `mypy --strict` on `src/gofile_tool`, `tools`, `examples`, and `tests/fixtures/service.py` | Mypy cache |
| `security` | `bandit -r src/gofile_tool -q` | None |
| `docs` | `build_pypi_description.py --check`, `generate_cli_reference.py --check`, `check_docs.py`, `audit_project_structure.py` | None |
| `docs-generate` | Regenerates `docs/PYPI_DESCRIPTION.md` and `docs/reference/cli-options.md` | Generated docs |
| `test` | Full offline `pytest` with statement + branch coverage gate | Coverage/pytest cache |
| `test-fast` | Full offline `pytest -q` without coverage instrumentation | Pytest cache |
| `build` | `python -m build --no-isolation` | `dist/` |

## 3. Change Checklist

1. Write deterministic offline unit/integration tests first.
2. Implement changes in the owning subsystem while keeping `import gofile_tool` and `import gofile_tool.cli` lazy and network-free.
3. If CLI commands/flags or Agent Skill files change, update `src/gofile_tool/skill/` + `skills/gofile-tool/`, run `python tools/dev.py docs-generate`, and verify `gft skill check --json`.
4. Run `python tools/dev.py check` before committing or packaging.
