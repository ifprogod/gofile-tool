# Release procedure (`0.2.3`)

Follow this checklist to verify, build, canonicalize, and publish a `gofile-tool` release. Nothing in this procedure uploads anything by itself.

## 1. Freeze source, version, and synchronized artifacts

1. Confirm every version-bearing file agrees on the target PEP 440 version (`0.2.3`):
   - `pyproject.toml` (`version`)
   - `src/gofile_tool/__init__.py` (`__version__`)
   - the first `CHANGELOG.md` heading (`## 0.2.3 — …`)
   - `README.md` and `README.en.md`
   - `docs/PYPI_OVERVIEW.md` (source of the generated `docs/PYPI_DESCRIPTION.md`)
   - `skills/gofile-tool/SKILL.md` and `src/gofile_tool/skill/SKILL.md` (`package_version`)

   `tests/contract/release/test_release_version.py` enforces this agreement; a released version must not be described as "unreleased".
2. Regenerate derived documentation and verify zero drift:

   ```bash
   python tools/dev.py docs-generate
   python tools/dev.py docs
   ```

3. Ensure no private token files, journals, `.egg-info`, `dist/`, `build/`, or benchmark fixtures exist in the working tree.

## 2. Run the full quality gate before packaging

```bash
python tools/dev.py check
```

`check` runs, in order: `ruff check`, `ruff format --check`, `mypy --strict` (runtime, `tools`, `examples`, `tests/fixtures/service.py`), `bandit -r src/gofile_tool -q`, the four documentation checks, and `pytest` with the `100%` statement + branch coverage gate. The individual commands are listed in [workflow](workflow.md) and [testing](testing.md).

## 3. Clean archive build, reproducible sdist, and artifact hygiene

```bash
release_tmp=$(mktemp -d)
git archive HEAD | tar -x -C "$release_tmp"
python -m build --no-isolation --outdir "$release_tmp/artifacts" "$release_tmp"
python -m twine check --strict "$release_tmp"/artifacts/*
python tools/quality/check_release_artifacts.py --artifacts "$release_tmp/artifacts"
```

- `tools/quality/check_release_artifacts.py` rejects unsafe or polluted archives and missing runtime/license resources; the default size ceiling is `--max-mib 20`.
- `tools/quality/reproducible_sdist.py SOURCE --epoch SOURCE_DATE_EPOCH --output DEST` normalizes sdist tar/gzip metadata under a fixed epoch without changing file contents or modes, and never overwrites an existing output.
- `.github/workflows/release-check.yml` builds from two independent `git archive HEAD` trees, canonicalizes both sdists with `SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)`, and requires `diff -qr` parity for wheel and sdist. It then runs `check_release_artifacts.py`, `twine check --strict`, a CycloneDX SBOM from an isolated wheel install, and provenance generation plus verification.
- Install the built wheel in a clean virtualenv outside the checkout and smoke-test `gft --version`, `gft doctor --local --json`, `gft commands --json`, and `gft skill check --json`.

## 4. Provenance and publication approval

```bash
python tools/quality/release_provenance.py --artifacts dist --commit "$(git rev-parse HEAD)" --output PROVENANCE.json
python tools/quality/release_provenance.py --artifacts dist --verify PROVENANCE.json
sha256sum dist/* PROVENANCE.json > SHA256SUMS
```

`release_provenance.py` creates and verifies local, unsigned provenance; it never publishes or attests. `tools/quality/environment_evidence.py --commit SHA --output FILE` records actual build/test host facts and is likewise not a signed attestation. Review `dist/*` contents and digests before uploading to TestPyPI and PyPI.

PyPI versions are immutable: never attempt to overwrite an existing version; ship fixes as a new version and yank superseded releases only with maintainer approval.

## 5. Continuous integration workflows

| Workflow | What it does |
|---|---|
| `.github/workflows/tests.yml` | `ubuntu-latest`, `windows-latest`, `macos-latest` × Python `3.9`–`3.14` with `pip install -e ".[dev,all]"` and `pytest -q`; a Python `3.13` job installs the hash-pinned lock, runs every `tools/dev.py` task, records unfiltered Bandit findings, builds, and checks release artifacts |
| `.github/workflows/ci.yml` | Docker validation: non-root read-only offline upload plan, Chromium sandbox with the reviewed seccomp profile, and seccomp namespace negative controls |
| `.github/workflows/smoke.yml` | Scheduled upstream smoke: `gft doctor` with the browser sandbox enabled; it creates an account only and never uploads, deletes, or downloads content |
| `.github/workflows/release-check.yml` | Double build, parity diff, artifact checks, `twine check --strict`, SBOM, provenance, and `SHA256SUMS` |

`tools/quality/run_python_matrix.py` runs the full offline suite on installed CPython interpreters through `uv`; it is a real interpreter run, not emulation.
