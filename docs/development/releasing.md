# Release procedure (`0.3.4`)

Follow this checklist to verify, build, canonicalize, and publish a `gofile-tool` release.

## 1. Freeze Source, Version & Synchronized Artifacts

1. Confirm `src/gofile_tool/__init__.py` (`__version__`), `pyproject.toml` (`version`), `src/gofile_tool/skill/SKILL.md`, `skills/gofile-tool/SKILL.md`, `CHANGELOG.md`, `README.md`, `README.en.md`, and `docs/PYPI_OVERVIEW.md` all agree on the target PEP 440 version (`0.3.4`).
2. Regenerate derived documentation files and verify zero drift:
   ```bash
   python tools/dev.py docs-generate
   python tools/dev.py docs
   ```
3. Ensure no private token files, journals, `.egg-info`, `dist/`, `build/`, or benchmark fixtures exist in the working tree.

## 2. Run Full Quality Gate Before Packaging

```bash
ruff check src tests tools examples typings
ruff format --check src tests tools examples typings
MYPYPATH=src:typings mypy --strict src/gofile_tool
MYPYPATH=src:typings mypy --strict --explicit-package-bases tools examples
bandit -r src/gofile_tool -q
pytest -q
python tools/quality/build_pypi_description.py --check
python tools/quality/generate_cli_reference.py --check
python tools/quality/check_docs.py
python tools/quality/audit_project_structure.py
```

## 3. Clean Archive Build, Reproducible Sdist & Artifact Hygiene

```bash
release_tmp=$(mktemp -d)
git archive HEAD | tar -x -C "$release_tmp"
python -m build --no-isolation --outdir "$release_tmp/artifacts" "$release_tmp"
python -m twine check --strict "$release_tmp"/artifacts/*
python tools/quality/check_release_artifacts.py --artifacts "$release_tmp/artifacts"
```

- `tools/quality/reproducible_sdist.py` normalizes sdist tar/gzip metadata under a fixed `SOURCE_DATE_EPOCH` and rejects symlinks/unsafe member paths; `.github/workflows/release-check.yml` builds from two independent `git archive HEAD` trees (`source-1`, `source-2`) and verifies byte-for-byte sdist + wheel parity.
- Install the built wheel in a clean virtualenv outside the checkout and smoke-test `gft --version`, `gft doctor --local --json`, `gft commands --json`, and `gft skill check --json`.

## 4. Provenance & Publication Approval

- Generate SHA-256 digests (`tools/quality/release_provenance.py`) and review `dist/*` contents before uploading to TestPyPI and PyPI.
- PyPI versions are immutable: never attempt to overwrite an existing version; ship fixes as a new version and yank superseded releases only with maintainer approval.
