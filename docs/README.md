# gofile-tool documentation `0.2.8` (PyPI latest `0.2.8`)

[README in English](https://github.com/ifprogod/gofile-tool/blob/main/README.md) · [Tiếng Việt README](https://github.com/ifprogod/gofile-tool/blob/main/README.vi.md) · [Official Agent Skill](https://github.com/ifprogod/gofile-tool/blob/main/skills/gofile-tool/SKILL.md)

Documentation set for **`gofile-tool 0.2.8`** (`0.2.8` is the latest PyPI release): installation (including QuickJS script execution in ~80 ms with no browser, Crypto AES-256-GCM, Browser and MCP), the high-performance CLI (`gft` / `gofile-tool` / `gf`), the Python SDK v3 (`Gofile` & `AsyncGofile`), the MCP server (`gft-mcp`, `stdio` / `streamable-http` / legacy `sse`), the bundled Agent Skill (`gft skill`), job-scale operations for 10 million files (SQLite WAL), two-way sync (`sync`), server-side deduplication (`dedup`), cloud clone (`clone`), generated schedules (`gft schedule-recipe`), the config-driven daemon (`gft daemon`), and the security/verification standards.

## Start by need

- **New users**: [Installation, extras and upgrading guide](guides/installation.md), [Upload to Gofile from the command line](guides/cli-upload.md) · [Short FAQ](guides/faq.md), then read the [main README](https://github.com/ifprogod/gofile-tool/blob/main/README.md) and the [CLI reference](reference/cli.md).
- **Advanced CLI, high-speed transfers & sync**: [CLI workflows](guides/cli-workflows.md) · [Workflow tiếng Việt](guides/cli-workflows.vi.md) (`--auth-mode quickjs`, `--segments 1..128`, `--upload-workers 1..256`, `stream-upload`/`stream-download`, `archive-upload`/`archive-download`, `pack-upload`/`pack-download`, `sync`, `dedup`, `clone`, `token-pool`, profiles, themes, scheduler, `gft daemon`).
- **Durable jobs, SQLite WAL & the download queue (`gft queue`)**: [Offline operations, journal reconciliation and the download queue](guides/operations-and-queue.md).
- **Python SDK v3 integration**: [Python SDK guide](guides/python-sdk.md) and the [Automation Contract](reference/automation-contract.md).
- **AI agents, MCP hosts & the Agent Skill**: [MCP guide (`gft-mcp`, up to 12 tools, 4 resources, 3 prompts; v1 output schema and tool hints)](guides/mcp.md) and the [Official Agent Skill (`gft skill` / `skills/gofile-tool/SKILL.md`)](https://github.com/ifprogod/gofile-tool/blob/main/skills/gofile-tool/SKILL.md).
- **Diagnostics & security**: [Error handling and recovery](guides/troubleshooting.md) · [When website tokens rotate and why tools break](guides/gofile-token-rotation.md) · [FAQ](guides/faq.md) · [Security policy](https://github.com/ifprogod/gofile-tool/blob/main/SECURITY.md).
- **Direction & comparisons**: [Roadmap](ROADMAP.md) · [Gofile tool ecosystem: full list](ecosystem/gofile-projects.md) · [Credits in the README](https://github.com/ifprogod/gofile-tool/blob/main/README.md#5-credits).

## All guides

- [5-minute quickstart: upload and download your first file](guides/quickstart.md)
- [One-page cheat sheet: the 10 commands you use every day](guides/cheatsheet.md)
- [Installation, extras, upgrading and uninstalling](guides/installation.md)
- [Free vs Premium accounts: tier limits and which commands work on which tier](guides/free-vs-premium.md)
- [Upload files from the command line](guides/cli-upload.md)
- [Downloads from the command line](guides/downloads.md)
- [CLI workflows: sync, streaming, encryption, backup](guides/cli-workflows.md)
- [Cookbook: ten copy-paste recipes for backups, two-way sync, temporary shares, mounts and schedules](guides/cookbook.md)
- [Offline operations, SQLite journals and the download queue](guides/operations-and-queue.md)
- [Policy & guardrails (`gft.policy.toml`)](guides/policy-and-guardrails.md)
- [MCP server for Claude / Cursor](guides/mcp.md)
- [Python SDK v3 (`Gofile`, `AsyncGofile`)](guides/python-sdk.md)
- [Website token rotation — why downloaders break](guides/gofile-token-rotation.md)
- [Troubleshooting, diagnostics and recovery](guides/troubleshooting.md)
- [rclone integration: official backend and `gft serve` endpoint](guides/rclone.md)
- [Frequently asked questions](guides/faq.md)
- Shell recipes in [`examples/`](https://github.com/ifprogod/gofile-tool/tree/main/examples): [429 token-pool rotation](https://github.com/ifprogod/gofile-tool/blob/main/examples/rotate-tokens.sh) · [folder upload](https://github.com/ifprogod/gofile-tool/blob/main/examples/upload-folder.sh) · [download a link list](https://github.com/ifprogod/gofile-tool/blob/main/examples/download-links.sh)
- [Gofile API cross-reference and compatibility](guides/gofile-api-compatibility.md)
- [Migration between versions](guides/migration.md)

## Full technical reference

- [CLI Reference: every command, alias, permission and example (`0.2.8`)](reference/cli.md).
- [CLI Options Catalog: generated from the full runtime parsers (`0.2.8`)](reference/cli-options.md).
- [Automation Contract: JSON Schema v1, exit codes, EN/VI i18n and SDK errors](reference/automation-contract.md).
- [Runtime limits: every numeric ceiling, flag scope and buffer size (`0.2.8`)](reference/limits.md).
- [Gofile API audit: what the public API actually exposes](reference/gofile-api-audit.md).
- [Public Gofile endpoint inventory and client support level](reference/gofile-api-inventory.md).
- [Docker, QuickJS/Chromium sandbox and container limits](https://github.com/ifprogod/gofile-tool/blob/main/docker/README.md).

## Repo-only drafts

Two pages live in this repository but not on the documentation site, because they read as
articles rather than reference. They are still covered by the same docs gates, so their commands
and numbers are checked:

- [Tutorial: Gofile in a CI/CD pipeline, and AI-agent uploads with `gft`](tutorials/cicd-and-agent-automation.md)
- [How to automate Gofile uploads of huge file sets without losing data](blog/automating-gofile-uploads.md)

## Development, testing and release

- [Contribution guide and quality gates](https://github.com/ifprogod/gofile-tool/blob/main/CONTRIBUTING.md).
- [Developer workflow: setup, `tools/dev.py check` and CI](development/workflow.md).
- [System architecture, `0.2.8` modules, state protocols and lazy imports](development/architecture.md).
- [Testing strategy, fixtures, 100% coverage and the Python matrix](development/testing.md).
- [Workspace layout and artifact hygiene](development/workspace.md).
- [Path map of the `0.2.3 beta thử nghiệm 5` restructure (`131` paths changed)](development/layout-map.md).
- [Clean build, reproducible sdist and PyPI release procedure](development/releasing.md).
- [Actual verification scope (offline & live E2E)](development/verification.md).
- [Free automation: the scans and reviews this repository runs, and the GitHub Apps that need one install](development/free-automation.md).
- [Changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) · [Compiled PyPI description](PYPI_DESCRIPTION.md) · [PyPI source overview](PYPI_OVERVIEW.md).
- [Apache License 2.0](https://github.com/ifprogod/gofile-tool/blob/main/LICENSE) · [NOTICE](https://github.com/ifprogod/gofile-tool/blob/main/NOTICE) · [Original MIT notice](https://github.com/ifprogod/gofile-tool/blob/main/LICENSES/MIT-original.txt).

## Reading conventions and automated verification

The identifiers `CONTENT_ID`, `FOLDER_ID`, `SHARE_CODE`, `JOB_ID` and paths like `/ABS/...` are placeholders: replace them with real resources you own or are allowed to access. Shell blocks in the documentation never run on their own; `tools/quality/check_docs.py` automatically checks Bash/Python/JSON syntax, the `gft` CLI grammar, internal links and Markdown anchors across the whole repository.

`docs/PYPI_OVERVIEW.md` is the independently authored PyPI source (absolute URLs or `#anchor` links only); `tools/quality/build_pypi_description.py` generates `docs/PYPI_DESCRIPTION.md`. `docs/blog/` and `docs/tutorials/` hold repo-only drafts: `web/scripts/lib/links.mjs` excludes them from the published site, so neither the sidebar nor `llms.txt` links them, while the same docs gates still scan them. Keep their commands, flags and limits correct; promote a page into `docs/guides/` with a sidebar entry in `web/astro.config.mjs` when it is ready to publish.

`docs/reference/cli-options.md` and `docs/reference/cli-options.vi.md` are both generated by `tools/quality/generate_cli_reference.py` from the runtime parsers; the Vietnamese wording lives in `tools/quality/cli_help_vi.json`, and a flag or option group without a translation fails generation instead of shipping English prose.
