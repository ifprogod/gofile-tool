# Contributing

Work from the repository root (`gofile-tool`). The PyPI distribution is `gofile-tool`; `gft`, `gofile-tool`, and `gf` invoke the unified CLI, `gft-mcp` launches the MCP stdio server, and `gft skill` manages the bundled official Agent Skill.

By participating in this project you agree to abide by the [Code of Conduct](CODE_OF_CONDUCT.md). Report security issues privately as described in [SECURITY.md](SECURITY.md), never in a public issue.

## 1. Environment Setup & Quality Gate (`0.2.7` preparation)

1. Create an isolated Python virtual environment and install all development + optional extras:
   ```bash
   python -m venv .venv
   . .venv/bin/activate
   python -m pip install -e '.[quickjs,crypto,dev,mcp,browser]'
   ```
2. Add focused unit/integration/security regression tests using local loopback fixtures — default tests must never require live network access or external credentials.
   Live-service checks are opt-in only: `python tools/smoke/validate_live_cycle.py --plan` rehearses the upstream drift cycle without network access, and the `Opt-in live API smoke` workflow (`.github/workflows/smoke-live.yml`) runs the same harness against `GOFILE_SMOKE_TOKEN` on manual dispatch — see [testing §5.1](docs/development/testing.md).
3. Keep transport, authentication, cryptography, filesystem guards, transfer engines, journals, CLI presentation, Agent Skill packaging, and MCP policy cleanly modularized. Every `.py` module under `src/` and `tools/` must carry a module docstring (`audit_project_structure.py`) and pass `mypy --strict`.
4. Run the full contributor gate before submitting changes:
   ```bash
   python tools/dev.py check
   ```
   `tools/dev.py check` runs:
   - `ruff check src tests tools examples typings`
   - `ruff format --check src tests tools examples typings`
   - `mypy --strict src/gofile_tool` and `mypy --strict --explicit-package-bases tools examples`
   - `mypy --strict tests/fixtures/service.py`
   - `bandit -r src/gofile_tool -q`
   - `python tools/quality/complexity_gate.py` (cyclomatic-complexity ratchet)
   - `build_pypi_description.py --check`, `generate_cli_reference.py --check`, `scan_vi_cli_reference.py`, `scan_doc_pairs.py`, `check_docs.py`, and `audit_project_structure.py`
   - `pytest` with statement + branch coverage

## 2. Documentation & Generated Artifacts

Whenever CLI flags, commands, limits, SDK methods, MCP tools, or Agent Skill files change:
1. Keep `src/gofile_tool/skill/` and `skills/gofile-tool/` synchronized and verify with `gft skill check --json`.
2. Update `README.md`, `README.vi.md`, `docs/PYPI_OVERVIEW.md`, guides (`docs/guides/*`), references (`docs/reference/*`), development docs (`docs/development/*`), and `CHANGELOG.md`.
3. Regenerate derived documentation artifacts:
   ```bash
   python tools/dev.py docs-generate
   python tools/quality/check_docs.py
   ```
   Never hand-edit `docs/PYPI_DESCRIPTION.md` or `docs/reference/cli-options.md`.

## 3. Licensing & Provenance

Compatibility target: Python `3.11–3.14` (`>=3.11` for `mcp`). Preserve `LICENSE` (Apache-2.0), `NOTICE`, and `LICENSES/MIT-original.txt`. Submit only contributions you are authorized to license under Apache-2.0. See [workflow](docs/development/workflow.md), [releasing](docs/development/releasing.md), and [verification](docs/development/verification.md).

## 4. Signed commits

New maintainer commits are signed with an SSH key and show as **Verified** on GitHub. Contributors are not required to sign, but signed commits are welcome:

```bash
git config gpg.format ssh
git config user.signingkey "$HOME/.ssh/id_ed25519.pub"
git commit -S -m "Describe the change"
```

Register the public key on GitHub under Settings → SSH and GPG keys with key type **Signing Key**. Commits that were pushed before signing was enabled stay unsigned; history is never rewritten to add signatures.

### Commit identity

Commit authorship is resolved by email, so the address matters as much as the name:

```bash
# id comes from https://api.github.com/users/<your-login>
git config user.name  "Your Name"
git config user.email "<id>+<login>@users.noreply.github.com"
git config core.hooksPath .githooks   # enables the repository's commit-msg guard
```

The bare `<login>@users.noreply.github.com` form is the legacy noreply address: GitHub matches it against whoever owns that login, which credits a stranger. `.githooks/commit-msg` rejects it locally. The display name is free-form and stays whatever you set in `user.name`.

## 5. Issue Triage and Response Time

- **Every new issue gets a first maintainer response within 24 hours of being opened.** A triage note counts: a label, a
  confirmation, a clarifying question, or a pointer to an existing issue. The 24-hour clock runs on calendar days.
- Questions, usage help and show-and-tell belong in [Discussions](https://github.com/ifprogod/gofile-tool/discussions);
  issues stay for bugs and feature requests.
- Use the [issue forms](https://github.com/ifprogod/gofile-tool/issues/new/choose) for bugs and feature requests; blank
  issues are disabled. Search first — duplicates are closed with a link.
- Issues labelled `good first issue` are scoped so that a newcomer can finish them in one pull request; each one lists
  its acceptance criteria.
- Pull requests are reviewed after the issue triage queue; please keep one logical change per pull request.
- **Security reports are handled separately** through the private channel in [SECURITY.md](SECURITY.md) (acknowledgement
  within 7 days) and must never be filed as a public issue.
