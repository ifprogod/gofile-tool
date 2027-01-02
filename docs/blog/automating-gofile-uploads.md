# How I automated Gofile uploads of huge file sets without losing data

> **Repo-only draft.** `web/scripts/lib/links.mjs` keeps `docs/blog/` and `docs/tutorials/` out of the published site, so neither the sidebar nor `llms.txt` links this page. The same docs gates still scan it: keep the commands, flags and limits correct, and turn it into a guide (a page in `docs/guides/` plus a sidebar entry in `web/astro.config.mjs`) when it is ready to publish.

A problem → solution story: batch uploads that failed halfway, no resume, no
verification — and how `gft` made the pipeline deterministic enough to trust.

## The problem

The job looked simple: push a large, continuously growing set of files to
Gofile on a schedule, keep the resulting links somewhere machine-readable,
and never lose track of what had already been uploaded. The first version
was a loop around `curl`. It worked — until it didn't:

- **Failures were silent.** A rate limit, a rotated website token or a flaky
  network produced the same empty response, and the loop happily moved on.
- **Nothing was resumable.** When the process died at file 4,000, there was
  no record of which of the first 3,999 had actually landed, so the whole
  batch started over — or worse, produced duplicates.
- **No verification.** "The command exited" was not the same as "the file is
  intact on the other side", and nobody could tell the difference in the log.

## What actually broke

Three separate things, discovered the hard way:

1. **Gofile's website token rotates.** Static `X-Website-Token` scraping died
   when the site moved to a dynamically generated browser-side token. Any
   script that read `config.js` once and cached it started returning
   `error-notPremium` or failing silently.
2. **Human-oriented output.** Rich, colored tables are great in a terminal
   and useless in a log file. Parsing them with `grep` broke every time the
   layout changed.
3. **No contract for failure.** Without documented exit codes, "retry" and
   "give up" were the same branch in the script.

## The solution

`gft` (the `gofile-tool` CLI) treats every one of those as a first-class
problem — see the [automation contract](../reference/automation-contract.md)
for the full spec:

- **Machine-readable output by default.** Every command accepts `--json` and
  prints a stable envelope: `ok`, `error.code`, `data`. Scripts branch on
  `error.code`, never on message text.
- **Documented exit codes** (`0–6` plus `130` for interrupts), so CI can
  distinguish "retry me" from "configuration is wrong" without parsing
  stdout.
- **Resumable jobs.** Uploads run as journaled jobs (`--job-dir`); a killed
  process is reconciled with `gft job-reconcile` instead of restarted.
  Details in the [operations and queue guide](../guides/operations-and-queue.md).
- **Browser-free authentication.** Website tokens are minted by embedded
  QuickJS in ~80 ms — no Chromium, no hand-copied token. See
  [why downloaders break](../guides/gofile-token-rotation.md).
- **Guardrails.** `gft.policy.toml` can deny commands, cap bytes and force a
  `--dry-run` first — see [policy and guardrails](../guides/policy-and-guardrails.md).

## What the workflow looks like now

Preflight, upload, and read the envelope like any other API:

```bash
gft doctor --local --json
gft upload ./report.pdf --public --json
gft download CONTENT_ID -o ./downloads -w 16 --segments 8 --auth-mode quickjs --json
gft job-status --job-dir ./upload.job --summary --json
gft commands --search upload --json
```

Everything a script needs is in the last line of stdout and in the process
exit code — nothing has to be scraped from a pretty-printed table.

## Results

- **Failures became explicit.** A non-zero exit plus `error.code` means the
  scheduler can retry exactly the files that failed, not the whole batch.
- **Interrupts are cheap.** The journal records progress, so a redeploy or a
  laptop sleep resumes instead of restarting.
- **Verification is part of the transfer**, not an afterthought: hash checks
  and `gft info` confirm what actually arrived.
- **The same commands run everywhere** — laptop, cron, CI — because the only
  inputs are paths, a token file and flags.

No magic: the win came from refusing to build automation on top of output
that was never meant to be parsed.

## Further reading

- [CLI reference — every command and alias](../reference/cli.md)
- [Automation contract — JSON envelope and exit codes](../reference/automation-contract.md)
- [Operations & queue — durable jobs at scale](../guides/operations-and-queue.md)
- [Policy & guardrails — deny-by-default behaviour](../guides/policy-and-guardrails.md)
- [Troubleshooting — error-code lookup](../guides/troubleshooting.md)
