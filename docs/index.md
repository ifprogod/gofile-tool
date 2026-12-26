---
hide:
  - toc
---

# gofile-tool {.hero-title}

### Verified file transfer for gofile.io, built for AI agents first, operators second. {.hero-subtitle}

**Unofficial** client: stable JSON output, documented exit codes, browser-free auth, and one implementation behind four names, CLI `gft`, Python SDK, MCP server `gft-mcp`, and an Agent Skill.

<p class="hero-badges" markdown>
[![PyPI](https://img.shields.io/pypi/v/gofile-tool?label=PyPI&color=5b21b6)](https://pypi.org/project/gofile-tool/)
[![Python](https://img.shields.io/badge/python-3.11%2B-5b21b6?logo=python&logoColor=white)](https://pypi.org/project/gofile-tool/)
[![License](https://img.shields.io/badge/license-Apache%202.0-5b21b6)](https://github.com/ifprogod/gofile-tool/blob/main/LICENSE)
[![Tests](https://img.shields.io/badge/tests-3516%20passed%20%7C%20100%25%20coverage-5b21b6)](https://github.com/ifprogod/gofile-tool)
</p>

---

## What you get

<div class="grid cards" markdown>

- :material-console: **CLI, `gft`**

  Upload, download, sync, dedup, packs, archives, queues.

  [CLI reference](reference/cli.md)

- :language-python: **Python SDK v3**

  `Gofile` + `AsyncGofile`, typed, 100 % coverage, `py.typed`.

  [SDK guide](guides/python-sdk.md)

- :material-server: **MCP server, `gft-mcp`**

  Up to 12 scoped tools, 4 resources and 3 prompts; v1 output schema and advisory tool hints for Claude, Cursor, any MCP host.

  [MCP guide](guides/mcp.md)

- :material-shield-check: **No browser needed**

  Website tokens minted by embedded QuickJS in ~80 ms, no Chromium, no X11.

  [How token minting works](guides/gofile-token-rotation.md)

- :material-flash: **Machine-friendly by design**

  Stable JSON envelope, `error.code`, documented exit codes `0–6` + `130`.

  [Automation contract](reference/automation-contract.md)

- :material-database: **Scales to 10 M files**

  Durable journals (JSON/SQLite WAL), `1..1024` file workers, `1..256` upload workers, FastCDC backup repos.

  [Operations & queue](guides/operations-and-queue.md)

</div>

## Quick start

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version
gft doctor --local --json
```

```bash
gft upload ./report.pdf --public --json          # upload with machine-readable output
gft download CONTENT_ID -o ./downloads -w 16 --segments 8 --auth-mode quickjs --json
```

![Terminal showing gft commands grouped into upload, download, and maintenance tables with flags](assets/cli-preview.svg){ loading=lazy }

<div class="grid cards" markdown>

- :material-download: **Install & extras**

  Python 3.11+, `[quickjs]`, `[crypto]`, `[mcp]`, Docker, Termux notes.

  [Installation](guides/installation.md)

- :material-rocket-launch: **Upload from the command line**

  Auth modes, resume/journal, verification, CI patterns.

  [CLI upload guide](guides/cli-upload.md)

- :material-cloud-download: **Command-line downloads**

  Segmented resumable transfers, adaptive scheduling, region probe, content-addressed cache.

  [Download guide](guides/downloads.md)

- :material-shield-check: **Policy guardrails**

  Declarative `gft.policy.toml`: deny commands, byte budgets, dry-run-first, overwrite control.

  [Policy & guardrails](guides/policy-and-guardrails.md)

- :material-frequently-asked-questions: **FAQ**

 20 short answers: tokens, exit codes, MCP, daemon, Windows, recovery.

  [FAQ](guides/faq.md)

- :material-robot: **For AI agents**

  Agent Skill (`gft skill`), MCP tools, `llms.txt` full-text dump.

  [MCP guide](guides/mcp.md)

</div>

!!! warning "Unofficial client"
    `gofile-tool` is an independent project, **not affiliated with or endorsed by gofile.io**.
    Content codes, folders and tokens are placeholders (`CONTENT_ID`, `FOLDER_ID`) , 
    replace them with resources you own or are allowed to access.

!!! success "Documentation is bilingual"
    Use the **language switcher** (top-right) to jump between English and Vietnamese
    on any page, one site, one switcher, no separate "English site"/"Vietnamese site".
    Machine consumers: [`llms.txt`](llms.txt) ·
    [full dump `llms-full.txt`](https://ifprogod.github.io/gofile-tool/llms-full.txt) ·
    [sitemap](https://ifprogod.github.io/gofile-tool/sitemap.xml).
