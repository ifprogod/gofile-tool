# Tutorial: Gofile in your CI/CD pipeline and AI-agent uploads with `gft`

Two practical integrations: (1) ship build artifacts to Gofile from a CI
pipeline with deterministic exit codes, and (2) let an AI agent upload through
the `gft-mcp` server with scoped permissions.

## Part 1 — CI/CD pipeline with `gft`

### What you need

- Python 3.11+ on the runner.
- A Gofile account token exported once to a **secret** (never committed).
- The target folder id (e.g. `vars.GOFILE_FOLDER` in GitHub Actions).

### Step 1: install a pinned tool

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version
gft-mcp --help
```

The QuickJS extra matters in CI: token minting runs embedded (~80 ms) with no
browser and no Chromium install on the runner.

### Step 2: write the token to a file, not an environment dump

```yaml
- name: Write Gofile token
  run: printf '%s' "${{ secrets.GOFILE_TOKEN }}" > "$RUNNER_TEMP/gofile.token"
```

`gft` prefers `--token-file` over ambient environment variables, so the secret
touches disk once, with runner permissions, and never appears in `ps` output.

### Step 3: preflight before spending the upload

```bash
gft doctor --local --json
```

`doctor --local` validates configuration and the token file offline — a cheap
gate that turns "mysterious failure at upload time" into a named check.

### Step 4: upload the artifacts as a job

```yaml
- name: Upload release artifacts
  run: >-
    gft upload ./dist
    --folder-id "${{ vars.GOFILE_FOLDER }}"
    --job-dir "$RUNNER_TEMP/upload.job"
    --token-file "$RUNNER_TEMP/gofile.token"
    --auth-mode quickjs
    --json
```

Equivalent one-liner used in local scripts (same grammar, verified against
the CLI reference):

```bash
gft archive-upload ./dist --folder-id FOLDER_ID --archive-compression none --token-file ./acc1.token --auth-mode quickjs --json
```

The `--job-dir` journal makes the step resumable: if the runner is
interrupted, re-running the job reconciles instead of re-uploading from
scratch.

### Step 5: branch on exit codes and `error.code`

```bash
gft download CONTENT_ID -o ./artifacts -w 16 --segments 8 --auth-mode quickjs --json
gft info CONTENT_ID --json
```

The [automation contract](../reference/automation-contract.md) documents
exit codes `0–6` plus `130` (interrupt): `0` success, retryable classes vs
configuration errors are distinct, so your `retry:` steps can be precise.
Always read `error.code`, never the localized `error.message`.

### Minimal GitHub Actions job

```yaml
name: release-artifacts
on:
  push:
    tags: ['v*']
jobs:
  upload:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - name: Install gofile-tool
        run: python -m pip install --upgrade 'gofile-tool[quickjs,crypto]'
      - name: Write Gofile token
        run: printf '%s' "${{ secrets.GOFILE_TOKEN }}" > "$RUNNER_TEMP/gofile.token"
      - name: Preflight
        run: gft doctor --local --json
      - name: Upload release artifacts
        run: >-
          gft upload ./dist
          --folder-id "${{ vars.GOFILE_FOLDER }}"
          --job-dir "$RUNNER_TEMP/upload.job"
          --token-file "$RUNNER_TEMP/gofile.token"
          --auth-mode quickjs
          --json
      - name: Check job summary
        run: gft job-status --job-dir "$RUNNER_TEMP/upload.job" --summary --json
```

### The bundled GitHub Action

The repository also ships a composite action (`action.yml`, listed on the GitHub Marketplace), so a workflow does not have to repeat the install steps:

```yaml
      - id: upload
        uses: ifprogod/gofile-tool@v1
        with:
          command: upload ./dist --folder-id ${{ vars.GOFILE_FOLDER }}
          token: ${{ secrets.GOFILE_TOKEN }}
          extras: crypto,zstd
      - run: echo '${{ steps.upload.outputs.result }}'
```

| Input | Default | Meaning |
|---|---:|---|
| `command` | — | Arguments after `gft`, quoted as one string |
| `token` | empty | Exported as `GOFILE_TOKEN`; never placed on `argv` |
| `version` | `0.2.7` | Package version the action installs |
| `extras` | empty | Comma-separated extras, e.g. `crypto,zstd` or `quickjs` |
| `json` | `true` | Append `--json` and fill the `result` output |
| `working-directory` | `.` | Where the command runs |

| Output | Meaning |
|---|---|
| `result` | Standard output: the `schema_version` `"1"` envelope when `json` is true |
| `ok` | `true` when `gft` exited `0` |
| `exit-code` | The numeric exit code |

The `@v1` tag tracks the action interface while `version:` chooses the `gft` release it installs, so a workflow can stay on the action contract and still move the tool deliberately. Anonymous uploads still need the command's own `--export-token FILE`; the action never adds flags you did not pass.

## Part 2 — AI-agent uploads with `gft-mcp`

`gft-mcp` is a dedicated entrypoint (there is no `gft mcp` subcommand)
speaking the standard MCP protocol over `stdio`, `streamable-http`, or legacy `sse`. See the
[MCP guide](../guides/mcp.md) for the full tool list.

### Step 1: install the MCP extra

```bash
python -m pip install --upgrade 'gofile-tool[mcp]'
gft-mcp --help
```

### Step 2: register the server with your MCP host

Claude Desktop / Claude Code style configuration (paths are yours to set):

```json
{
  "mcpServers": {
    "gofile": {
      "command": "/ABS/venv/bin/gft-mcp",
      "args": [
        "--read-root", "/ABS/gofile-mcp/read",
        "--download-root", "/ABS/gofile-mcp/downloads",
        "--allow-network",
        "--allow-account"
      ]
    }
  }
}
```

Key properties of this setup:

- **Local tools first.** `gofile_plan_upload` and `gofile_job_status` are
  always on and never touch the network — the agent can plan before it acts.
- **Explicit scopes.** Remote tools register only with the matching
  `--allow-*` flag *and* a `GOFILE_TOKEN` in the server environment.
  Start narrow; widen deliberately.
- **Rooted filesystem.** `--read-root` / `--download-root` bind what the
  agent can see and write — no ambient home-directory access.

### Step 3: the agent flow

1. The agent calls `gofile_plan_upload` (metadata only) to show you the file
   list and total size.
2. You approve; it runs the upload through the same journaled job machinery
   as the CLI.
3. It reports `gofile_job_status` progress and the final envelope — the same
   `ok` / `error.code` contract as `gft --json`.

Because output is JSON end-to-end, the agent never has to interpret a
human-formatted table, and a failure is an `error.code` it can reason about.

### Safety notes

- Keep `gofile:delete` / `gofile:admin` scopes out of agent configs unless
  you have a concrete need — the server registers no tools for them by
  default.
- Prefer `--transport streamable-http --host 127.0.0.1` only on a trusted
  machine; the default `stdio` transport keeps the server inside the host
  process boundary.
- Job journals are local files: treat `--job-dir` contents as sensitive.

## Further reading

- [MCP guide — 12 scoped tools, resources, prompts](../guides/mcp.md)
- [CLI upload guide — auth modes, resume, CI patterns](../guides/cli-upload.md)
- [Automation contract — JSON envelope, exit codes](../reference/automation-contract.md)
- [Policy & guardrails — deny-by-default](../guides/policy-and-guardrails.md)
- [Operations & queue — durable jobs](../guides/operations-and-queue.md)
