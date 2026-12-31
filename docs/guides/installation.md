# Installation, extras, upgrading and uninstalling (`0.2.8`)

Match the source revision **`0.2.8`**. PyPI distribution: `gofile-tool`; Python namespace: `gofile_tool`; CLI: `gft` / `gofile-tool` / `gf`; MCP server: `gft-mcp`; download checker: `gft-check-downloads`; bundled Agent Skill: `gft skill` (`sk`).

## 1. Platform requirements and extras groups

The current upgrade branch targets **Python 3.11+** for the full project, including all extras. The `0.2.4` baseline remains on its previous support range; this floor increase in `0.2.5` is breaking, so check the [migration guide](migration.md) before upgrading. Always use a dedicated virtualenv (never `sudo pip`).

The base dependencies are always installed: `requests>=2.31,<3`, `PySocks>=1.7.1,<2`, `requests-toolbelt>=1.0,<2`, `rich>=13.7,<16`, `defusedxml>=0.7,<1`.

| Extra | Bundled libraries | Purpose |
|---|---|---|
| *(base)* | see above | offline planning, `verify`, `schema`, `profile`, `skill`, `commands`, `examples`, `completion`, `doctor --local`, `queue`, and `--auth-mode api` |
| `[quickjs]` | `quickjs>=1.19,<2` | **Recommended first**: embedded sandbox (script execution ~80 ms, `64 MiB` RAM; first call ~210 ms including script load) generates `websiteToken` for `--auth-mode quickjs` and `--auth-mode auto` **without installing a 300 MB browser** |
| `[crypto]` | `cryptography>=51.0.1` | encrypt/decrypt the `GFTENC01` stream (AES-256-GCM + PBKDF2-HMAC-SHA256 `200,000` rounds), `GFTENC02` (Argon2id, X25519, filename encryption), `GFTENC03` (multi-recipient envelope), Ed25519 sign/verify; required for `encrypt`, `decrypt`, `keygen`, `sign`, `verify-sig`, `envelope-encrypt`, `envelope-decrypt`, `archive-upload --key-env`, `archive-download --key-env`, `repo --key-env`, `pack-* --sign-key-env` |
| `[mcp]` | `mcp>=2.4,<2.5` (Python `>=3.11`) | MCP server `gft-mcp`: 12 scope-permissioned tools, 4 resources (the content preview is a resource template) and 3 prompts; see the [MCP guide](mcp.md) |
| `[browser]` | `playwright>=1.66.0,<2` | headless Chromium for `--auth-mode browser` (also run `python -m playwright install chromium`) |
| `[http2]` | `httpx[http2]>=0.27,<1` | `AsyncGofile` uses `httpx.AsyncClient(http2=True)`; without `httpx` it falls back to the synchronous `Gofile` transport |
| `[zstd]` | `zstandard>=0.22,<1` | `--archive-compression zstd` and backup specs with `compression: "zst"`; without it the command returns `INVALID_INPUT` |
| `[keyring]` | `keyring>=25,<26` | `--token-keyring service:account` reads credentials from the OS keyring |
| `[all]` | all Python-compatible feature extras above | installs everything compatible with the running Python; all feature extras are available on supported Python 3.11+ |
| `[dev]` | `pytest>=8`, `pytest-cov>=7`, `coverage>=7.10`, `hypothesis>=6`, `build>=1`, `ruff>=0.17.7`, `jsonschema>=4`, `mypy>=1.15`, `bandit>=1.8`, `types-defusedxml>=0.7` | development, 100% coverage testing and quality gates |
| `[release]` | `build>=1`, `twine>=6` | build and check release artifacts |

The seven feature extras are `mcp`, `browser`, `quickjs`, `crypto`, `http2`, `zstd`, `keyring`; `[all]` requests all seven, while no Python markers are needed for `mcp` or `browser`. `gft doctor --local --json` reports the install status of `playwright`, `quickjs`, `cryptography` and `mcp`.

## 2. Install from PyPI (recommended)

```bash
# Lightweight, full-featured install for the CLI, AI agents, Docker and CI/CD:
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version
gft doctor --local --json

# Add Chromium for --auth-mode browser:
python -m pip install --upgrade 'gofile-tool[browser,quickjs,crypto,mcp]'
python -m playwright install chromium
```

On Linux, if you use Chromium and system libraries are missing:

```bash
python -m playwright install-deps chromium
```

Common variants:

```bash
# No website token needed (--auth-mode api only), no extras:
python -m pip install --upgrade gofile-tool

# Everything:
python -m pip install --upgrade 'gofile-tool[all]'

# Add zstd, keyring and HTTP/2 for the async SDK:
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,zstd,keyring,http2]'
```

## 3. Install from a source checkout

Run from the directory containing `pyproject.toml` (the build needs `setuptools>=77` and `wheel`):

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[quickjs,crypto,dev,mcp,browser]'
gft --version
gft doctor --local --json
gft skill check --json
```

On Windows PowerShell activate with `.venv\Scripts\Activate.ps1`; on `cmd.exe` use `.venv\Scripts\activate.bat`.

## 4. Pinned Python 3.13 Linux install with hash checks

```bash
python -m pip install --require-hashes -r constraints/quality-py313-linux.txt
python -m pip install -e '.[dev,mcp,browser]' --no-deps --no-build-isolation
```

`constraints/quality-py313-linux.txt` is the full lock for the quality environment (dev + every extra); `constraints/release-py313-linux.txt` is the dedicated production/release lock used by the [release process](../development/releasing.md). The Dockerfile uses the same lock with `pip install -c constraints/quality-py313-linux.txt '.[browser]'`.

## 5. Entry points after install

| Command | Purpose |
|---|---|
| `gft`, `gofile-tool`, `gf` | the same CLI (`gofile_tool.cli:entrypoint`) |
| `gft-mcp` | MCP server over stdio / streamable HTTP (`gofile_tool.integrations.mcp.launcher:main`) |
| `gft-check-downloads` | same program as `gft check` (`gofile_tool.jobs.temp_downloads:main`) |
| `python -m gofile_tool.jobs.download_queue` | same program as `gft queue` |

## 6. Quick post-install check

```bash
gft --version
gft doctor --local --json
gft doctor --auth-mode quickjs --json
gft schema --json
gft commands --group transfer
gft queue list --queue-dir ./queue-test
gft skill check --json
gft completion bash > ./gft-completion.bash
```

- `doctor --local` is fully offline; `doctor --auth-mode quickjs` needs network to fetch the token-generation script.
- `gft queue list` on a non-existent directory returns an empty list and creates nothing.
- `gft completion SHELL` prints the completion script without contacting Gofile.

To install the official Agent Skill into your AI coding agent's skills directory (Claude Code, Codex, Cursor, Arena…):

```bash
gft skill install -o ~/.claude/skills --json
```

`gft skill install` writes to `./.agents/skills` by default; use `--force` to overwrite an existing copy. See [cli-workflows](cli-workflows.md) for profile configuration and operational workflows.

## 7. Docker

The official image runs as the unprivileged user `10001:10001`, `WORKDIR /downloads`, `ENTRYPOINT ["gft"]`, `CMD ["--help"]`, with a `HEALTHCHECK` running `gft --version` every 60 seconds. Every version tag also publishes it to the GitHub Container Registry (build it yourself with `docker build -t gft-local .` if you prefer):

```bash
docker pull ghcr.io/ifprogod/gofile-tool:v0.2.8     # version tags keep the `v`; :latest follows the newest tag
docker run --rm --network none ghcr.io/ifprogod/gofile-tool:v0.2.8 --version
docker run --rm -v "$PWD/downloads:/downloads" -v "$PWD/gft.token:/run/gft.token:ro" \
  ghcr.io/ifprogod/gofile-tool:v0.2.8 quota --token-file /run/gft.token --json
```

See [docker/README.md](https://github.com/ifprogod/gofile-tool/blob/main/docker/README.md) for the Chromium seccomp profile and token mounting.

## 8. Homebrew (macOS / Linux)

```bash
brew tap ifprogod/gofile-tool
brew install gofile-tool
brew test gofile-tool
brew upgrade gofile-tool
brew uninstall gofile-tool
brew untap ifprogod/gofile-tool
```

## 9. Safe upgrades and uninstalling

Before upgrading:

1. Record the current version (`gft --version`) and back up private token files (`0600`) plus the `--job-dir` / `--queue-dir` directories.
2. If upload jobs are still `inflight`, run `gft job-reconcile --job-dir DIR --apply --token-file FILE` with the same bound account before `--resume`.
3. Download-queue jobs are bound to the SHA-256 fingerprint of the token that started them; keep the same account when `--resume`.
4. Upgrade with `python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'` (keep your current extras set), then re-run `gft doctor --local --json` and `gft skill check --json`.

`python -m pip uninstall gofile-tool` does not delete downloaded data, token files, profiles (`~/.config/gofile-tool/profiles.json`), queues or runtime locks in `{tempdir}/gft-locks-{uid}`, review and clean them up according to your own security policy. See also [migration](migration.md), [troubleshooting](troubleshooting.md) and the [automation contract](../reference/automation-contract.md).
