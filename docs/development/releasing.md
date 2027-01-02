# Release procedure (`0.2.8`)

Follow this checklist to verify, build, canonicalize, and publish a `gofile-tool` release. Steps 1–3 verify and build; publication happens in step 4 through the `Release` workflow.

## 1. Freeze source, version, and synchronized artifacts

1. Confirm every version-bearing file agrees on the target PEP 440 version (`0.2.8`):
   - `pyproject.toml` (`version`)
   - `src/gofile_tool/__init__.py` (`__version__`)
   - the first released `CHANGELOG.md` heading (`## 0.2.8 — …`) — a `## X.Y.Z — Unreleased`
     section may sit above it, and is what the release commit rewrites into a dated heading
   - `README.md` and `README.vi.md`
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

`check` runs, in order: `ruff check`, `ruff format --check`, `mypy --strict` (runtime, `tools`, `examples`, `tests/fixtures/service.py`), `bandit -r src/gofile_tool -q`, the eight documentation checks, and `pytest` with the `100%` statement + branch coverage gate. The individual commands are listed in [workflow](workflow.md) and [testing](testing.md).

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
- A bare `python -m build` produces an sdist whose tar/gzip metadata embeds directory mtimes, so two builds of identical content differ byte-for-byte; reproducible sdist hashes are therefore only guaranteed after `reproducible_sdist.py` canonicalization (or the CI double-build in `release.yml`). The wheel is already reproducible with `SOURCE_DATE_EPOCH` alone.
- `.github/workflows/release.yml` builds from two independent `git archive HEAD` trees, canonicalizes both sdists with `SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)`, and requires `diff -qr` parity for wheel and sdist. It then runs `check_release_artifacts.py`, `twine check --strict`, a CycloneDX SBOM from an isolated wheel install, and provenance generation plus verification.
- Install the built wheel in a clean virtualenv outside the checkout and smoke-test `gft --version`, `gft doctor --local --json`, `gft commands --json`, and `gft skill check --json`.

## 4. Provenance and publication

```bash
python tools/quality/release_provenance.py --artifacts dist --commit "$(git rev-parse HEAD)" --output PROVENANCE.json
python tools/quality/release_provenance.py --artifacts dist --verify PROVENANCE.json
sha256sum dist/* PROVENANCE.json > SHA256SUMS
```

`release_provenance.py` creates and verifies local, unsigned provenance; it never publishes or attests. `tools/quality/environment_evidence.py --commit SHA --output FILE` records actual build/test host facts and is likewise not a signed attestation.

Publication is automated by `.github/workflows/release.yml` and needs no API token:

1. One-time setup on PyPI: project `gofile-tool` → Manage → Publishing → Add a new publisher → GitHub, with owner `ifprogod`, repository `gofile-tool`, workflow name `release.yml`, and environment name `pypi`.
2. Tag the release commit `vX.Y.Z` and publish a GitHub Release for that tag.
3. The `package` job reruns the whole suite and the reproducible double build on the tag commit, then stages the wheel, sdist, SBOM, `PROVENANCE.json`, and `SHA256SUMS` as one artifact.
4. The `publish` job (GitHub environment `pypi`, restricted to `v*` tags) checks that the tag matches the package version and that the checksums verify, attaches every file to the GitHub Release, and uploads only the wheel and sdist to PyPI with `pypa/gh-action-pypi-publish`. The OIDC identity replaces a token, and the action generates PEP 740 attestations, so PyPI shows provenance for both files.
5. A manual run of the workflow packages and verifies only; it never uploads or publishes.
6. **Recovery — attaching assets when the Release run cannot pass:** if a tag was cut before a lock refresh and the `package` job fails, run the `Attach release assets` workflow (`workflow_dispatch`) with that tag as the input. It rebuilds from the tag, re-runs the artifact checks, and attaches the wheel, sdist, `PROVENANCE.json`, and `SHA256SUMS` to the existing release using the workflow token; it never publishes to PyPI.

PyPI versions are immutable: never attempt to overwrite an existing version; ship fixes as a new version and yank superseded releases only with maintainer approval.

### Verify the publication (do this, do not assume it)

```bash
# 1. PyPI holds the version, with the files you expect
curl -sS https://pypi.org/pypi/gofile-tool/json | python -c "import json,sys; d=json.load(sys.stdin); \
  print(d['info']['version']); [print(f['filename'], f['digests']['sha256']) for f in d['urls']]"

# 2. The release carries the verified files
gh release view "vX.Y.Z" --json assets --jq '.assets[].name'

# 3. The container tag exists
tok=$(curl -s "https://ghcr.io/token?scope=repository:ifprogod/gofile-tool:pull&service=ghcr.io" \
  | python -c "import json,sys; print(json.load(sys.stdin)['token'])")
curl -sS -H "Authorization: Bearer $tok" https://ghcr.io/v2/ifprogod/gofile-tool/tags/list

# 4. The published wheel behaves — install it away from the checkout
python -m venv /tmp/smoke && /tmp/smoke/bin/pip install "gofile-tool[quickjs,crypto,mcp]==X.Y.Z"
/tmp/smoke/bin/gft --version && /tmp/smoke/bin/gft-mcp --version
/tmp/smoke/bin/gft doctor --local --json && /tmp/smoke/bin/gft commands --count
```

A release is only "done" when those four checks pass; `Release` and `Publish container image` finishing green is
necessary but not sufficient, because publication happens in a separate job from packaging.

The container image follows the same tag (`docker-publish`), so `ghcr.io/ifprogod/gofile-tool:v0.2.8` (the release tag, `v` included) and `:latest` describe exactly the commit the wheel was built from. Publishing needs no stored registry secret: the job logs in with the workflow token, and no third-party action ever sees the credential. A `workflow_dispatch` run builds and smoke-tests the image but never pushes it, and the tag must match the package version before anything is built.

## 5. Continuous integration workflows

| Workflow | What it does |
|---|---|
| `.github/workflows/ci.yml` | `ubuntu-latest` and `macos-latest` (Python `3.11`–`3.14`) with `pip install -e ".[dev,all]"` and `pytest -q`; a Python `3.13` job installs the hash-pinned lock, runs every `tools/dev.py` task, records unfiltered Bandit findings, builds, and checks release artifacts |
| `.github/workflows/pr-agent.yml` | Pull-request reviewer: PR-Agent answers `/review`, `/describe`, `/improve` and `/ask` in a pull request comment and reviews `opened`/`reopened`/`ready_for_review` events with a free OpenRouter route named in `.pr_agent.toml`. It runs on `pull_request`, so a pull request from a branch in this repository is reviewed automatically and a fork pull request is reviewed when someone comments `/review` (`pull_request_target` would cover forks automatically, but GitHub restricts that event on public repositories by default); it never checks out or executes the pull request's code, and needs the `OPENROUTER_API_KEY` secret |
| `.github/workflows/docker-validation.yml` | Docker validation: non-root read-only offline upload plan, Chromium sandbox with the reviewed seccomp profile, and seccomp namespace negative controls |
| `.github/workflows/smoke.yml` | Scheduled upstream smoke: `gft doctor` with the browser sandbox enabled; it creates an account only and never uploads, deletes, or downloads content |
| `.github/workflows/smoke-live.yml` | Manual upstream drift detector (issue #134): on `workflow_dispatch` only, it runs the account → upload → info → download → verify → quota → delete cycle through `tools/smoke/validate_live_cycle.py` with the guest-scoped `GOFILE_SMOKE_TOKEN` secret, fails on the first broken step, and uploads the JSON report |
| `.github/workflows/release.yml` | Double build, parity diff, artifact checks, `twine check --strict`, SBOM, provenance, and `SHA256SUMS`; on a published GitHub Release it also attaches those files to the release and publishes the wheel and sdist to PyPI through Trusted Publishing |
| `.github/workflows/docker-publish.yml` | Container image: on a `v*` tag it builds the repository `Dockerfile` from the tag commit, checks the tag against the package version, runs the image offline (`--network none --read-only`) as a smoke test, and pushes `ghcr.io/<owner>/<repo>:<tag>` plus `:latest` with the workflow token |

`tools/quality/run_python_matrix.py` runs the full offline suite on installed CPython interpreters through `uv`; it is a real interpreter run, not emulation.
