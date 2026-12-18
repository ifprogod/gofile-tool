# Policy & guardrails (`gft.policy.toml`) (`0.2.4`)

Declarative safety rails that run **before every command** — local or network —
at a single dispatch choke point. A policy file can deny commands, cap how many
bytes one run may plan, restrict destructive commands to `--dry-run`, and forbid
`--force` overwrites. No file means no guardrails; a present but malformed file
**fails closed**.

## Discovery order

1. `--policy FILE` (shared by every command)
2. `$XDG_CONFIG_HOME/gofile-tool/gft.policy.toml` (default `~/.config/gofile-tool/gft.policy.toml`)
3. `./gft.policy.toml` in the current working directory

A missing file is not an error. An explicit `--policy` path that does not exist
is `INVALID_INPUT`.

## Keys (all optional; unknown keys are rejected)

| Key | Type | Effect |
| --- | --- | --- |
| `deny` | list of command names | Running any listed command raises `POLICY_DENIED` (exit `3`). Names are validated against the real command vocabulary, so a typo (`delte`) fails at load time instead of silently never firing. |
| `max_bytes_per_run` | integer bytes | One combined byte budget per run. Upload, transfer (both directions, including external transfers), pack (metadata + data) and archive index counting share the same cap; exceeding it raises `POLICY_DENIED` (exit `3`). |
| `require_dry_run_first` | list of command names | Those commands may only run with `--dry-run` under this policy; a real run raises `POLICY_DENIED` (exit `3`). |
| `allow_overwrite` | boolean (default `true`) | When `false`, `--force` that would overwrite existing data raises `POLICY_DENIED` (exit `3`). |

```toml
# team.policy.toml — example guardrails for a shared runner
deny = ["empty-recycle"]
max_bytes_per_run = 50_000_000_000   # 50 GB planned bytes per run
require_dry_run_first = ["archive-extract"]
allow_overwrite = false
```

```bash
# Plan first — always safe under every policy:
gft upload ./dataset --folder-id FOLDER_ID --policy ./team.policy.toml --dry-run --json

# The same run without --dry-run is refused when the policy lists the command:
gft archive-extract FOLDER_ID -o ./restored --policy ./team.policy.toml --json
```

## Enforcement, exit codes and bypass

- `enforce_policy()` runs at the single command choke point **before** any
  command executes; byte budgets are re-checked while transfers stream.
- `POLICY_DENIED` maps to **exit `3`**, the same class as `ACCESS_DENIED` /
  `NOT_FOUND`.
- `GFT_POLICY_BYPASS=1` skips enforcement and records the bypass in the
  control-plane audit log (see the automation contract).
- The MCP server exposes the active policy (for example `allow_overwrite`) as a
  resource so agents can adapt before acting.

## See also

- [Automation contract](../reference/automation_contract.md) — exit codes, audit log, bypass accounting.
- [Operations & queue](operations-and-queue.md) — running guarded commands unattended.
- [Troubleshooting](troubleshooting.md) — decoding `POLICY_DENIED`.
