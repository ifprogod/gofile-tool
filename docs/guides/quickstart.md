# Five-minute quickstart: upload and download your first file (`0.2.8`)

Install the CLI, send one file to Gofile, get it back — the whole path fits in
five minutes. Everything heavier (journals at scale, sync, MCP, the SDK) waits
under [Next steps](#4-next-steps).

## 1. Install

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version
```

Prefer an isolated environment or a system package manager:

```bash
pipx install 'gofile-tool[quickjs,crypto,mcp]'
brew tap ifprogod/gofile-tool && brew install gofile-tool
```

Docker, Termux, extras and uninstall: [Installation](installation.md).

## 2. Upload one file

```bash
gft upload ./report.pdf --public --json
```

The JSON on stdout carries the content id in `data.id` — that string is your
download ticket. `--public` makes the file readable by anyone holding the
link; drop it to keep the file inside your folder.

## 3. Download it back

```bash
gft download CONTENT_ID -o ./downloads --json
```

Replace `CONTENT_ID` with the `data.id` from step 2. The CLI verifies size
and hashes before reporting success; failures use the documented exit codes
from the [CLI reference](../reference/cli.md).

## 4. Next steps

- **Large or interrupted uploads** — journals, resume, queues: [CLI workflows](cli-workflows.md)
- **Auth, tokens, multi-account pools** — [Upload guide](cli-upload.md)
- **Agents and automation** — [MCP server](mcp.md) · [Automation contract](../reference/automation-contract.md)
- **Python** — [SDK v3](python-sdk.md)
- **Content as a local directory** — `gft serve --mount`: [rclone bridge](rclone.md)
- **First-run problems, offline** — `gft doctor --local` (six checks, reads no credential): [Operations and queue](operations-and-queue.md)
- **Stuck?** — [Troubleshooting](troubleshooting.md) · [FAQ](faq.md)
