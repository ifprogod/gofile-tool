# Changelog

User-visible changes are grouped by release. Dates are publication dates; unreleased
changes may still change before publication.

Paths in entries older than `0.2.3` name files as they were at that release; `docs/development/layout-map.md` lists their current locations.

> **Verification note (`2026-12-19`):** dates recorded below (including `2026-12-07` through `2026-12-15`) are historical relative to this review. Changelog entries describe repository records; this file alone does not prove that a version was published or an external action occurred. Verify tags and artifacts before making release claims.

The `0.2.3 beta thử nghiệm 1`–`5` entries are the experimental betas that followed the first local `0.2.3` build (2026-12-02) and preceded the published `0.2.3` (2026-12-13).

## 0.2.9 — Unreleased

### Security

- **The MCP launcher no longer has a taint path from the bearer token to stderr:** CodeQL
  `py/clear-text-logging-sensitive-data` (alert #34, `launcher.py:421`) flagged
  `print(f"Invalid MCP policy: {redact(error)}")` because the policy layer returned
  `(error, token)` from one function, so the two values shared one data-flow path and the message
  looked secret-derived. Validation and resolution are now separate: `_bearer_policy_error()` decides
  whether the configuration is acceptable and can only return `None` or a fixed sentence, and
  `_http_bearer()` resolves the token afterwards, on the success path only, raising instead of
  returning it next to an error. `redact()` stays as defence in depth, and two tests pin the
  behaviour: a rejected policy prints its reason with a token configured and never the token, and an
  unusable `--http-token-file` prints `--http-token-file: <reason>` without the file's contents.

- **Four free gates on a public repository, and the hardening the first one found:** `zizmor` audited
  the workflow files and reported eleven things — ten `actions/checkout` steps that left
  `GITHUB_TOKEN` in `.git/config` where an uploaded artifact could pick it up (all now
  `persist-credentials: false`), and one `issue_comment` trigger in `pr-agent.yml` that is deliberate,
  guarded and now carries the justification next to the trigger. From there the repository gained
  `dependency-review.yml` (a diff that adds a `high` or `critical` advisory fails the pull request),
  `workflow-audit.yml` (zizmor on every workflow, reporting to the Security tab),
  `image-scan.yml` (trivy on the image the release publishes, `ignore-unfixed` so only fixable
  findings fail, weekly so a moved base image becomes a rebuild) and `scorecard.yml` (OpenSSF
  Scorecard, weekly, published with a short-lived OIDC token). None of them needs a secret or a paid
  account. Two tests keep the shape: `test_checkout_steps_do_not_persist_credentials` and
  `test_sarif_uploads_use_a_distinct_category`. `docs/development/free-automation` lists what runs,
  what the scans already found, which GitHub Apps need one install by the owner (two of them are
  already commenting on this repository's pull requests) and what is deliberately not added.
- **The prose-claim gate no longer under-counts a local run:** `check_site_stats.py` counted
  `git ls-files --cached`, so two documentation pages that were written but not yet staged were
  invisible to a local gate that then reported green — the push failed on five jobs with `78 != 76`.
  The count now includes untracked-but-not-ignored files (`--others --exclude-standard`), and
  `test_site_stats_count_untracked_files` keeps the flag in the command line.

- **Every workflow token is read-only at the top level:** the OpenSSF Scorecard this round added scored
  `Token-Permissions` `0` — "detected GitHub workflow tokens with excessive permissions" — because
  `static.yml`, `docker-publish.yml`, `attach-release-assets.yml` and `pr-agent.yml` granted their write
  scope to every job in the file, including the ones that only read. Each write scope now sits on the
  job that uses it (`pages`/`id-token` for the deploy, `packages` for the image push, `contents` for
  the release upload, `issues`/`pull-requests` for the review), the top level is `contents: read`, and
  `test_workflow_tokens_are_read_only_at_the_top_level` keeps it that way.

### Added

- **Pull requests are reviewed by an agent, on a free model:** `.github/workflows/pr-agent.yml`
  runs [PR-Agent](https://github.com/the-pr-agent/pr-agent) (`v0.51.0`) on `pull_request`, plus
  `/review`, `/describe`, `/improve` and `/ask` in a pull request comment. `pull_request_target`
  would have covered fork pull requests automatically too, but GitHub restricts that event on
  public repositories by default and the first run failed with a startup error before any job
  started, so the automatic review is limited to branches in this repository and a fork pull
  request is reviewed when someone comments `/review` (an `issue_comment` runs from the default
  branch, where the secrets exist). It never checks out or executes the pull request's code:
  PR-Agent reads the diff through the GitHub API. `.pr_agent.toml` names
  a free OpenRouter route (`z-ai/glm-5.3:free`) with two free fallbacks and sets
  `custom_model_max_tokens`, without which every `:free` route fails with a MAX_TOKENS error before
  the model is called. Automatic review is limited to `opened`/`reopened`/`ready_for_review` so the
  free tier's rate limit is not spent on every push. A comment the review itself posts fires
  `issue_comment` again, and those runs are skipped by the job condition — the concurrency group now
  includes the event name, because with a shared group the skipped runs cancelled the review that was
  already calling the model. The repository needs one secret: `OPENROUTER_API_KEY`.
- **A word shouted in full caps is an identifier too:** the per-section identifier comparison in
  `check_doc_parity.py` now also collects spans that are entirely `SCREAMING_CASE` without an
  underscore, because `HEAD`, `CONNECT`, `CHANGELOG` and the `TARGET` placeholder render as code
  on one page and as plain text on the other. Three sections were aligned: `README.vi.md` left
  `HEAD` (twice) and `CONNECT` in plain text, its `CHANGELOG` line likewise, and
  `docs/guides/cli-workflows.vi.md` **dropped the fact** that `sync --pull` takes the remote code
  as `TARGET` — the Vietnamese bullet only said it does not use `--folder-id`.
- **The Markdown-file count is now a checked claim:** `check_site_stats.py` derives how many
  Markdown files `check_docs.py` walks (`88` today) and fails when a prose sentence quotes another
  number, so the `86` that had been sitting in `docs/development/verification{,.vi}.md` cannot come
  back.
- **The Vietnamese help gate is symmetric:** `scan_vi_cli_reference.py` used to fail only when a
  translation *lost* a `--flag` or a number. It now fails when the two sets differ in either
  direction, matching the rule `check_i18n_coverage.py` applies to runtime messages, because a help
  entry that invents `--offline` or `30` misleads the reader just as much as one that drops them.
  All `209` entries already agree.
- **`tools/dev.py` checks the tooling before it runs anything:** a task whose interpreter cannot
  import what it needs (`radon` for the complexity ratchet, the package itself for `test`) now
  stops immediately with the missing module names and two ways to fix it — install `-e .` plus
  `requirements-dev.txt`, or run `.venv/bin/python tools/dev.py <task>` — instead of dying several
  minutes into the chain with a traceback. `--dry-run` still prints the commands without requiring
  anything.
- **A section must mark up the same identifiers in both languages:** `check_doc_parity.py` now
  collects, per section, every code span that names something the product has — a `--flag`, a
  `SCREAMING_CASE` constant, a dotted key (`error.code`), a file name, or a single-word command
  (`gft dedup`) — and fails when the English and the Vietnamese section disagree. Prose and example
  sentences stay out of scope, so a translated sentence is fine but a translated flag, or an
  identifier that renders as code on one page and as plain text on the other, is not. Eleven
  sections were aligned: `README.vi.md` left `NO_COLOR` in plain text, `docs/ROADMAP.md` did not
  name the `--version` fast path the Vietnamese page names, `docs/blog/automating-gofile-uploads.md`
  said "a dry run" where the Vietnamese page shows `--dry-run`, `docs/development/verification.md`
  wrote `--flags` against `--flag`, `docs/guides/cli-workflows.md` named `--export-token` only inside
  a longer span, `docs/guides/operations-and-queue.vi.md` listed the rejected flags without
  `--lang`, and `docs/reference/automation-contract.md` broke an inline `gft help COMMAND` span
  across a line break. The check also caught a **command that does not exist**:
  `docs/guides/cli-upload.md` recommended "`gft plan`-style validation", and `gft plan` is rejected
  by the parser; the row now says that `upload --dry-run` plans offline and `gft verify` compares
  against a local hash.
- **The block order rule now includes headings and lists:** the per-section order comparison used to
  look at code blocks and tables only, so a section could move a list below the sample it explains
  without failing. It now records `h3`, `h4`, `list`, `code` and `table` marks in reading order, with
  runs collapsed and prose ignored — where a paragraph breaks a list is a translation choice, the
  order of the blocks around it is not. All `38` pairs already satisfied it.
- **Every translated runtime message must state the same flags and the same numbers:**
  `check_i18n_coverage.py` now compares each entry of `CATALOG`, `TEMPLATES` and `MOUNT_MESSAGES`
  with its English key and fails when the `--flag` set or the number set differs **in either
  direction** — a message that drops `--token-file`, or invents a limit the English does not state,
  describes something the user cannot run. Numbers are compared after locale normalisation, so
  `10,000` and `10.000` agree. Two of the `935` entries disagreed and are fixed:
  "Chia cho 0 trong GF(2^8)" wrote a digit where the English says "zero", and the Vietnamese
  `doctor --local` message named the flag while the English message said only "Local doctor", so
  the English message now names `--local` too.
- **Every section of every pair is now compared on its own:** `check_doc_parity.py` cuts a page
  without numbered headings into `##` sections by position (the numbered ones were already matched
  by number) and compares each section's `###`/`####` count, code-block, table-row and list-item
  counts and numeric claims. It also compares the **order** of the code blocks and tables inside a
  section, because equal counts still allow a table and a sample to swap places between languages.
  Five figures were hiding in one language only and are now aligned: `docs/README.md` linked to a
  "Five-minute quickstart" while the page title says `5`-minute, `docs/ROADMAP.md` spelled out
  "fifteen-minute" where the Vietnamese page wrote `15`, `docs/guides/faq.md` wrote "four resources
  and three prompts" against `4` and `3` in the Vietnamese page, and
  `docs/blog/automating-gofile-uploads.vi.md` said "Exit khác 0" where the English page says
  "non-zero" — prose that reads as a measurement.
- **The Vietnamese CLI help must keep its flags and its numbers:** `scan_vi_cli_reference.py` now
  also reads `tools/quality/cli_help_vi.json` and fails when a translation drops a `--flag` or a
  number its English source states. The new rule and a duplicate-target audit found seven wrong
  translations in the `209` help entries: `--workers` was documented with the queue wording
  ("jobs*workers <=4096"), `--force`'s sentence was reused for `--export-token` (losing both
  `--export-token` and `0600`), `-o/--out` was described as the skills directory, a positional
  argument was called a selection limit, `--dry-run`'s text was reused for the upload planner, and
  `exit 4` had been glued into "exit4". Each is corrected and the catalogue regenerated.
- **The structural contract now covers every pair, not just the README:** `check_doc_parity.py`
  compares the heading sequence and the fenced code-block, table-row and list-item counts of all
  `38` English/Vietnamese pairs, and for the `27` pairs whose sections are numbered it compares each
  numbered section separately — `###`/`####` count, block counts and numeric claims. A figure that
  drifts from one section into another now fails even when the whole-file figure sets still agree.
  The `README.md`/`README.vi.md` pair keeps its table-of-contents contract. Three pairs failed the
  wider scope and were aligned: `docs/guides/cli-workflows.vi.md` turned the English `Control`
  table into six bullets (and split one `repo` bullet in two), `docs/reference/cli.vi.md` never
  gained the `history` bullet the English page has, and `docs/guides/cli-upload.vi.md` wrote
  "0 byte đĩa tạm" where the English page says "zero temp disk". Per-section comparison also caught
  three missing figures: the `200.000` PBKDF2 iterations in `cli-workflows.vi.md`, and the profile
  `0600`/sample-profile facts that the Vietnamese page had but the English page had dropped.
- **The pairs must also run the same examples:** both scopes now compare every example `gft`
  command line — leading `VAR=...` assignments and trailing comments stripped — and fail when one
  file shows a command the other does not. Translating the comment is expected; changing the
  command is not, because a reader who follows the English guide and a reader who follows the
  Vietnamese guide must run the same thing. Two pairs failed that check and were aligned:
  `docs/guides/cli-workflows.vi.md` used `--search stream`, `help archive-upload`, `gft download` and
  `./vm-disk.raw` where the English page used `--search archive`, `help stream-upload`, `gft dl` and
  `./vm.raw`, and `README.md` was missing the `gft repo --repo-action check` example the Vietnamese
  page still showed.
- **Every documentation pair is now checked for the numbers it quotes:** `check_doc_parity.py`
  compares all `38` English/Vietnamese pairs under the checkout, not just the README. The README pair
  keeps the strict structural contract (section numbering, `###`/`####` skeleton, code-block and
  table-row counts, per-section numbers and table-of-contents anchors); every other pair under
  `docs/` is compared on numeric claims alone, so a stale test count, module count, quota, limit,
  measurement or date in one language fails the `docs` task. Comparison normalises locale digit
  grouping (`10,000` = `10.000`) and the decimal separator (`2.0` = `2,0`) before comparing, and
  ignores numbers inside fenced samples.
- **Five documentation pairs carried real drift and were corrected by the new check:** `ROADMAP.md`
  had lost the `9` expansion-command figure the Vietnamese page still quoted, `testing.vi.md` and
  `rclone.vi.md` spelled "non-zero" with a digit, `cli-workflows.vi.md` claimed "hoàn toàn offline"
  where the English page claimed `100%` and the English page had dropped the `[A-Za-z0-9_-]{1,64}`
  profile-name pattern, and `quickstart.md` titled itself "Five-minute" while the Vietnamese page
  said `5`. Each was fixed in the direction that keeps the fact, never by deleting the number.
- **The two README files are now structurally identical and gated:** `README.vi.md` is not a
  shorter or longer document any more. Both files carry the same `31` numbered sections in the same
  order, the same subsection skeleton, the same number of fenced code blocks and table rows per
  section, and the same numeric claims — the Vietnamese document keeps its extra depth (network
  diagnostics, the documentation map, the disposable-check option table, the four streaming
  subsections) and the English document gained the same depth in English, while the four sections
  the Vietnamese file could not have translated before (queue example, docs map, profile tables,
  MCP gate table) were written in both. New gate `tools/quality/check_doc_parity.py` runs inside
  `python tools/dev.py check` (`docs` task): it fails when section numbering, the `###`/`####`
  counts, the code-block count, the table-row count or any numeric claim (test counts, module and
  package counts, catalogue size, version, MCP tools/resources/prompts, limits) differs between the
  two files, tolerating only locale digit grouping (`10,000` vs `10.000`) and unit spelling
  (`7200s` vs `7200 s`). It also validates that every table-of-contents entry matches the heading
  slug, in both languages, so a renamed section cannot leave a dead anchor; `18` unit tests cover
  the gate itself, including a standing assertion that the two shipped README files are in parity.
- **Every help page carries a real example:** the ten commands without one (`daemon`, `backup-run`,
  `backup-drill`, `schedule`, `schedule-recipe`, `plugin-list`, `controlplane-user-add`,
  `audit-verify`, `envelope-encrypt`, `envelope-decrypt`) and the nine front-end commands (`check`,
  `profile`, `queue`, `skill`, `plugin`, `mcp`, `commands`, `examples`, `state`) now end their help
  with a copy-pasteable `Example:` line, and `tests/unit/cli/test_help_format.py` fails if a page
  loses its example or if an example stops parsing as a `gft` invocation.
- **`gft doctor --local` reports an `RCLONE` check:** `ok` when `rclone` is on `PATH` (the check never echoes the
  resolved path, so the report stays as paste-safe as the rest of the allowlist), `warning` with the install link and
  the WebDAV fallback when it is not, and a matching `doctor --local --fix-plan` entry with the install commands.
  The lookup is `shutil.which` only, so the report stays offline and never runs rclone. This surfaces a missing
  `serve --mount` dependency during diagnostics instead of at mount time (#202).

### Fixed

- **Help entries no longer run together on a narrow terminal:** argparse printed one option
  directly under the previous option's wrapped text and shrank the description column toward
  nothing, so on a phone the end of one option's explanation read as the start of the next flag's
  invocation. A shared `GftHelpFormatter` now separates entries with a blank line, moves each
  invocation onto its own line below `72` columns, wraps prose at the terminal width instead of
  letting it run off screen, and keeps `Example:` lines unwrapped so they stay pasteable. The
  command groups and quick-start block keep their authored columns, and the bare-`gft` footer
  stacks its pointers on a narrow terminal.
- **`register` appears once in the command surface:** the core command list and `*OPERATIONS` both
  named it, so the `gft -h` choices and shell completion listed the command twice. The union is
  deduplicated in the parser and in `gft completion`.
- **Frontend commands name `--lang` when they refuse it:** `check`, `queue`, `profile`, `skill`, `plugin`,
  `commands`, and `examples` have their own parsers, so `gft check --lang vi` used to fail with an argparse
  message about the positional action. It now returns `INVALID_INPUT` with exit `2`, the message
  `gft check does not accept --lang.` (translated for `--lang vi`), and `gft help check` as `error.suggestion`
  — for `gft check --lang vi` and for the global spelling `gft --lang vi check` alike (#207).

- **The pull-request reviewer walks past a congested free route instead of waiting on it:** the
  automatic review of PR #240 spent 18 minutes retrying and the review of PR #241 never arrived —
  the job was cancelled mid-call at its 20-minute limit. The provider's own answer names the cause:
  `z-ai/glm-5.3:free is temporarily rate-limited upstream`, `limit_source:
  upstream_provider_shared_pool`, `provider_error_code: overloaded`. A free route is a pool shared
  with everyone else, so `CONFIG__NUM_RETRIES=0` (the action rejects `num_retries` in repo settings
  as host-only) now sends a 429 straight to the next route, `.pr_agent.toml` chains five free
  routes served by four different providers, `config.ai_timeout` caps one call at two minutes with
  `retry_same_model_on_timeout = false`, and the job timeout drops to 15 minutes — above the
  7.5-minute worst case of the chain, so a fully congested pool fails visibly instead of hanging.
  Measured on the first run after the change (PR #242, run 53294927421): two routes refused in
  0.3 s, the third answered in 24 s, and the review — one review comment plus one inline finding —
  was published 96 seconds after the job started, against 18 minutes on PR #240 and never on #241.

- **`--dry-run` help names `serve --mount`:** the shared help sentence now says it plans transfers
  (upload planning reads local metadata only) or prints the `rclone` argv for `serve --mount`,
  in English and Vietnamese, instead of describing only the transfer family (#201).

### Documentation

- **The prose-claim gate checks every number again:** `check_site_stats.py` exempted any line that
  mentioned a version, a tag or a commit, and `docs/development/verification.md` names `0.2.8` on the
  same line as the current counts — so the whole line was skipped and the page kept advertising
  `274/274` templated messages after the catalogue reached `275`. The exemption is now scoped to ±90
  characters around each number (version, tag, commit sha, "baseline", "snapshot", "checkout"), which
  immediately surfaced that page and the `61`-command / `10`-tool snapshot at the top of
  `docs/ROADMAP.md`. `pytest --collect-only` is now a claim source too, so the collected-total
  sentences cannot rot.
- **Three counters were a release behind and are back in sync:** `TEST_BADGE_TOTAL`, the four badges in
  `docs/index.md`, `docs/index.vi.md` and `web/src/landing/index.{en,vi}.mdx`, and the test-module
  counts in both READMEs and `docs/development/testing.md` now read `3757` collected tests in `346`
  modules (unit `277`, contract `34`, security `21`, integration `14`). The new
  `tests/contract/tooling/test_docs_inventory.py` compares the constant with a real
  `pytest --collect-only` run, so adding tests without moving the badge fails in CI.
- **`docs/ROADMAP.md` starts from the current line:** the snapshot section is `0.2.8` (`75` catalogued
  commands, MCP `12` tools / `4` resources / `3` prompts, Linux/macOS on Python `3.11+`) instead of the
  `0.2.4` figures, the `9`-versus-`11` expansion-command discrepancy is gone, and the `0.2.7` and
  `0.2.8` sections are in release order again.
- **The workspace map covers the whole tree:** `docs/development/workspace.md` (+ `vi`) now names
  `.github/workflows/pr-agent.yml` and the five `tools/quality/` scripts it had never listed
  (`build_mcp_bundle.py`, `check_doc_parity.py`, `check_i18n_coverage.py`, `check_site_stats.py`,
  `score_mcp_surface.py`). The same new gate fails when a workflow, a quality tool or a user guide is
  missing from either language, and `docs/README.md` now links `guides/cookbook.md` like every other
  guide.
- **Small format fixes:** the unlabelled `rclone mount` fence in `docs/guides/rclone.md` (+ `vi`) is
  tagged `text`, and the stray space before the comma on line 120 of `docs/index.md` (+ `vi`) is gone.

## 0.2.8 — 2026-12-31

Published `2026-12-31`: tag `v0.2.8`, the PyPI artifact (Trusted Publishing) and the container
image on GHCR all build from this tree. The `Release` workflow built the wheel and sdist twice from
independent `git archive` trees, required byte parity, ran `twine check --strict`, generated a
CycloneDX SBOM plus provenance, and published to PyPI with attestations.

Verified after publication: PyPI serves `0.2.8` (wheel `ec2eea8a…`, sdist `f4fee562…`), the GitHub Release
carries the wheel, sdist, `release-sbom.cdx.json`, `PROVENANCE.json` and `SHA256SUMS`, GHCR serves `v0.2.8`
and `latest`, and a clean `pip install "gofile-tool[quickjs,crypto,mcp]==0.2.8"` reports `gft 0.2.8` /
`gft-mcp 0.2.8` with `gft commands --count` at `75`. `Formula/gofile-tool.rb` points at that sdist's URL and
checksum, and the busy-port fix answers in English and Vietnamese from the published wheel.

### Added

- **`gft serve --mount DIR`:** the local gateway can now appear as a local directory. `--mount` runs the WebDAV gateway in
  a background thread and executes `rclone mount :webdav: DIR --webdav-url <endpoint>/ --vfs-cache-mode writes` in the
  foreground, then shuts the gateway down when rclone exits and reports `rclone_exit`. The design choice is deliberate:
  Gofile returns signed, expiring download links and offers neither rename nor random write, so a natively implemented
  FUSE driver would have to fake POSIX semantics, while rclone's VFS layer already models exactly that. Refused with
  `MOUNT_UNAVAILABLE` when `rclone` is not on `PATH`, `INVALID_INPUT` for a non-WebDAV protocol, a relative directory, or
  a combination with `--serve-requests`, and `UNSAFE_PATH` for a symlink or a missing directory. `--rclone-arg` appends
  flags to the rclone argv (repeatable) and `--dry-run` prints that argv without mounting. Documented in
  `docs/guides/cli-workflows.md` §6 (EN + VI) and the generated CLI catalogs.
- **`tools/quality/score_mcp_surface.py`:** an offline scorer for the published MCP surface with the same weights a
  directory uses — protocol compliance, schema quality, security, reliability, performance. It performs a real stdio
  JSON-RPC handshake (initialize, then two `tools/list` calls for stability), validates every `inputSchema` and
  `outputSchema` against draft 2020-12, probes the path guard for a traversal escape, confirms network tools stay behind
  the token gate, and times the build plus the `--version` fast path. `--json` prints the machine-readable report and
  `--min-score` turns it into a gate. Measured on this tree: **92.1 → 100.0 (grade A)**.
- **Consistent rejection channel:** an argument the schema refuses (missing required value, empty string, out-of-range
  number, unknown key) now returns the documented `{ok: false, error: {code: INVALID_INPUT}}` envelope with
  `isError: true` instead of the SDK's `Error executing tool <name>: 1 validation error for <name>Arguments …`, which
  named an internal model and a field path on a channel the result contract says is always the envelope.
  `~/.mcp-observatory` (`--deep`) showed 8 of 10 tools answering that way; the fix validates before the SDK does.
- **Explicit `required` in every published `inputSchema`:** a tool whose arguments all have defaults now publishes
  `"required": []` instead of omitting the key, so a directory can tell "nothing is mandatory" from "the publisher forgot".
  Found by `@kryptosai/mcp-observatory` (`[info] Has properties but no 'required' array declared` on `gofile_plan_upload`
  and `gofile_job_status`); tools with mandatory arguments are unchanged.
- **MCP schema metadata:** every one of the 12 tools now publishes a human-readable `title`, and all 28 tool parameters
  carry a JSON Schema `description`, so a client or a directory can render the surface without the guide. `gofile_upload`
  and `gofile_download` publish `idempotentHint=false` instead of `null`, because a retry can create another remote file
  or hit `COLLISION`. `docs/guides/mcp.md` §11 documents the surface and the score (EN + VI).

- **`--server-card` / `--public-url`:** the HTTP transports can publish
  `GET /.well-known/mcp/server-card.json` — transport, auth scheme, and the live tool surface — so a directory
  crawler can read the server without a session. It is off by default (it makes the granted tool names public),
  rejected on `stdio`, answers without the bearer token, and never carries a token, root path, or result payload.
- **`tools/quality/build_mcp_bundle.py`:** builds an MCP Bundle (`.mcpb`, manifest `0.3`) that pins
  `gofile-tool==<version>` through `uvx`, maps `read_root`/`token`/`allow_network` to the launcher's own flags, and
  produces byte-identical archives for one tree. `--validate` runs `mcpb validate`.

- **Cookbook (`docs/guides/cookbook.md` + `cookbook.vi.md`):** ten copy-paste recipes — one-way and two-way sync, temporary
  shares, resumable downloads, WebDAV/S3 mounts via `gft serve`, encrypted archives, snapshot repositories, OS schedules
  through `schedule-recipe`, offline queue drains, and a read-only MCP setup — each naming the guardrail that applies.

### Changed

- **`web/public/llms.txt` mirror gate:** `tools/quality/check_docs.py` now fails when the committed copy differs from
  `docs/llms.txt` or `docs/robots.txt`. The site build copies both files into `web/public/` (`web/scripts/sync-docs.mjs`),
  so a stale mirror shipped old bytes until the next build; the copy in this commit was 12 lines behind and is resynced.
- **`.githooks/commit-msg`:** a repository-shipped local hook rejects the legacy
  `<login>@users.noreply.github.com` author address, which GitHub resolves to whoever owns that login, and
  `CONTRIBUTING.md` documents the `<id>+<login>@users.noreply.github.com` form plus `git config core.hooksPath
  .githooks`.

### Documentation

- **rclone guide §3:** `docs/guides/rclone.md` (and `.vi.md`) document `gft serve --mount` — the fixed argv, the
  refusal table, why the mount is an rclone wrapper instead of an in-tree filesystem, and the fact that a
  real-rclone mount in CI is still open (#206).
- **Migration and troubleshooting:** the migration guide gains a `0.2.7` → `0.2.8` entry (new flags, the
  `--dry-run` scope, and the busy-port error-code change), and the troubleshooting guide documents the busy-port
  behaviour with its `--port 0` fix.
- **Contribution tiers:** `CONTRIBUTING.md` §5 explains the `difficulty: starter` / `intermediate` / `advanced`
  labels and how to pick one; twelve issues (#201–#212) carry acceptance criteria and the files to touch.
- **Stale claim removed:** the Vietnamese README said `gft queue` does not accept `--json`, which contradicted
  `docs/reference/cli.md` §2 and the runtime (queue prints the v1 envelope under `--json`).

### Fixed

- **A taken port is no longer reported as a filesystem failure.** `gft serve`, `gft webui`, and `gft mcp` binding a
  busy port raised `OSError(EADDRINUSE)`, which the CLI boundary mapped to `FILESYSTEM_ERROR: Filesystem operation
  failed: Address already in use` with the suggestion "Check permissions, free space, and the destination path" —
  wrong on every count for a port conflict. It now returns `INVALID_INPUT` with `Address already in use: another
  process holds that port; pass --port 0 for an ephemeral port or choose a free port` (EN + VI), and the
  troubleshooting guide documents the behaviour.

## 0.2.7 — 2026-12-29

Published `2026-12-29`: tag `v0.2.7`, the PyPI artifact (Trusted Publishing) and the container
image on GHCR all build from this tree.

### Added

- **Vietnamese coverage ratchet for runtime messages (PR #179, issue #153):** `i18n/catalog.TEMPLATES`
  translates interpolated messages by matching a rendered sentence back onto its `{}` template, so
  every message an error constructor raises now has a Vietnamese rendering without touching a call
  site. The catalog grew from `223` to `650` fixed sentences and `272` templates, and
  `tools/quality/check_i18n_coverage.py` (part of `tools/dev.py check`) scans the whole runtime
  package and fails when coverage drops below the recorded floor. Measured coverage: static
  `602/602` and templated `272/272` (`100%` both); hand-written rules keep their established
  wording (`3 of 5 files failed` still renders `3/5 file thất bại`).
- **`--stream-json` for every long-running command (PR #178, issue #155):** `sync`, `pack-upload`,
  `pack-download`, `archive-upload`, `archive-download`, `stream-upload`, `stream-download`, `dedup`,
  `repo`, `backup-run`, `backup-drill`, `lifecycle`, `batch`, `pack-heal`, and `verify` now accept
  `--stream-json`, advertise it in `gft help COMMAND`, and emit `command_start` before the first
  network call, one `item_done` per item the result reports, and `command_done` with `ok` and
  `elapsed_ms`; a failed run still emits its `command_done` with `ok: false` before the error
  envelope, so no stream ends without a terminal event.
- **`gft state` — read-only local-state inventory (PR #177, issue #154):**
  `gft state` reports every root a maintenance command would touch — upload job
  journals (`--job-dir`), the persistent download queue (`--queue-dir`, listed only
  when named), lock directories (`--lock-dir`), the blob cache (`--cache-dir`), the
  profiles file, the plugin allowlist, and the policy file — with `exists`, `entries`,
  `bytes`, `newest`, skipped `symlinks`, and `truncated` per root plus a `totals`
  block. It opens no client, reads no token, and creates nothing, so a machine that
  has never logged in reports all-missing instead of failing; symlinked roots are
  never followed, and the walk stops at `MAX_ENTRIES` (`200,000`) per root and says
  `truncated: true` rather than reporting a short count as complete.
- **Container image publishing (PR #142):** `.github/workflows/docker-publish.yml`
  builds the root `Dockerfile` from the tag commit on every `v*` tag, refuses a tag that
  disagrees with `pyproject.toml`, smoke-tests the image offline
  (`docker run --rm --network none --read-only --tmpfs /tmp … --version`), and pushes
  `ghcr.io/<owner>/<repo>:<tag>` plus `:latest` with the workflow token through raw
  `docker login/build/push` — no third-party action ever sees the registry credential.
  `workflow_dispatch` builds and verifies but never pushes.
- **Supervised `daemon` schedule recipe (PR #142):** `gft schedule-recipe daemon
  --config-file FILE` renders one long-lived service around `gft daemon run`:
  `Type=simple`, `Restart=always`, `RestartSec=5s`, `KillSignal=SIGTERM` with
  `After=network-online.target` on systemd, `RunAtLoad`/`KeepAlive` on launchd, and
  `schtasks /sc onstart /rl highest` on Windows. The recipe requires `--config-file`
  (a config-less `gft daemon run` is rejected), expands `~`, refuses `--every`/`--at`
  because the daemon owns each job's interval, and the option is now advertised and
  accepted by `schedule-recipe` under the shared option policy.
- **Opt-in live drift detector (PR #143, issue #134):**
  `tools/smoke/validate_live_cycle.py` runs the shortest cycle that notices a moved
  route or renamed field — account, upload, info, download, verify (SHA-256),
  quota, delete — against a throwaway guest fixture, touching only the file it
  creates; `--plan` prints the sequence with no network access, `--new-account` mints
  a guest account, and the JSON report records per-step status and latency, both
  digests, and `website_script_sha256`. `.github/workflows/smoke-live.yml` runs it on
  `workflow_dispatch` only with the guest-scoped `GOFILE_SMOKE_TOKEN` secret (or a
  minted account), offers an account/quota-only probe, fails on the first broken
  step, and uploads the report.
- **`gft history` (PR #144):** one read-only index over every job journal below
  `--root`. A `FILE` target hashes that file once and queries with its size, SHA-256,
  and MD5; `--size`/`--sha256`/`--md5`/`--limit` query explicitly. SQLite journals
  open `mode=ro` (with an `immutable` fallback for a locked WAL directory), JSON
  snapshots are only decoded, symlinked journals and vendor directories are skipped,
  the walk stops at depth 4, and corrupt or foreign journals are reported under
  `journals_skipped` instead of failing the query. Matches carry the journal path,
  backend, job-relative path, state, `file_id`, both digests, size, and the journal
  modification time, newest journal first.
- **Read-only journal dashboard (PR #145):** `gft webui --root DIR` turns the local
  console into a dashboard over the journal tree. `/api/jobs` summarizes every
  journal (file count per state, backend, modification time) and
  `/api/history?size=&sha256=&md5=` answers the same lookup as `gft history`. Every
  `/api/*` response still requires the `X-GFT-Token` header, the public shell carries
  no data and keeps its self-only CSP, cells are built with `textContent`, and the
  console cannot write, repair, or delete a journal.
- **`PLATFORM_SUPPORT` doctor check (PR #146, issue #94):** `gft doctor --local`
  reports whether this platform is supported — `ok` on Linux and macOS, a warning
  elsewhere that names issue #94, points at WSL2 or a Linux container, and states
  that planning and `--dry-run` still work while transfers may fail with
  `FILESYSTEM_ERROR`. `filesystem_guard` keeps reporting the guard the process
  actually has.

- **Read-only MCP search and link tools (PR #150, issue #133):** `gft-mcp` gains
  `gofile_search` (folder-scoped name search with optional `created_after`/`created_before`,
  returning only `id`, `name`, `type`, `size`, `md5` — never a link) and `gofile_links`
  (bounded `{id, name, url}` listing for one content id, with an explicit
  "every URL is a credential" warning and a `notice` when the content exposes no link).
  Both are read-only, both sit behind `--allow-account` under the `gofile:account:read`
  scope, both honour `max_files` with a `truncated` flag, Premium-only server rejections
  map to the standard error envelope, and the tool table in `docs/guides/mcp.{en,vi}.md`
  plus every "10 tools" claim across the docs moves to `12`.

- **`gft cleanup` prunes stale `pack-upload` resume journals (PR #151, issue #127):**
  the sweeper now covers both locations in one envelope. Resume journals
  (`$XDG_STATE_HOME/gofile-tool/gft.pack-resume.<sha256>.jsonl`, one per source digest,
  append-only and bounded at 1 MiB) are removed only when they have been idle for
  `--resume-older-than` (default `30d`), reported under `resume_journals` with
  `bytes_reclaimable`, and previewed unless `--apply` is passed. Only regular files whose
  name carries the exact prefix and suffix are ever candidates — the telemetry
  `journal.jsonl`, lock files and symlinks are skipped by name and by type, and a vanished
  entry is counted as unsafe instead of raising. `removed` now reports the total across both
  sweeps.

- **`pack-upload` serializes concurrent runs on one source (PR #152, issue #129):**
  the resume journal is now protected by a per-digest advisory lock file
  (`$XDG_STATE_HOME/gofile-tool/gft.pack-resume.<sha256>.lock`, `0600`, held only for the
  resume decision and each append, released when the descriptor closes). A second run on the
  same source waits up to five seconds and then fails with `BUSY` (exit `4`, `retryable`)
  rather than interleaving an append with the journal's trim rewrite. A lock file left behind
  by a killed process carries no lock — the OS drops it with the process — so stale files
  never block later runs, and an unusable state directory disables the lock instead of failing
  the upload, matching the journal's best-effort rule.

- **Repository-wide naming pass (PR #157):**
  - *Documentation language convention unified.* `X.md` is English and `X.vi.md` is Vietnamese in
    every directory, matching the repo root; the retired `X.en.md` form no longer exists in the tree. 24 English pages
    dropped the `.en` infix, and `docs/README.md`, `docs/ROADMAP.md` and
    `docs/ecosystem/gofile-projects.md` — previously Vietnamese under a bare name — now hold the
    English text with the Vietnamese copy at `X.vi.md`. `tools/quality/scan_doc_pairs.py` now
    enforces the single rule and reports any resurrected `.en.md` page.
  - *Documentation names are kebab-case.* `reference/automation_contract`, `reference/gofile_api_audit`
    and `reference/gofile_api_inventory` became `automation-contract`, `gofile-api-audit` and
    `gofile-api-inventory`; the site keeps the old URLs alive through `astro.config.mjs` redirects.
  - *Module names describe their domain role.* `transfers/pack/send.py` → `upload.py` (pairs with
    `download.py`), `gateways/xml_mini.py` → `xml_codec.py`, `gateways/range_util.py` →
    `http_ranges.py` (joins `http_stream.py` / `http_errors.py`), `hardening.py` →
    `extraction_hardening.py` (pairs with `process_hardening.py`), and
    `cli/command_help/simple{,_advanced,_service,_transfer}.py` → `usage{,…}.py`.
  - *Maintenance script and test names follow the module they cover.* `tools/quality/bench_rate.py` →
    `benchmark_rate.py`; `test_xml_mini.py`, `test_range_util.py` and `test_hardening.py` renamed with
    their modules (`tests/contract/layout/golden.py` updated in the same commit).
  - *The rule is written down.* `docs/development/layout-map.md` (+ `.vi.md`) gained a "Naming
    conventions" section listing the rules, what they renamed, and the three names deliberately kept
    with the reasoning (such as `jobs/temp_downloads/`).
  No behaviour change: imports, CLI surface, envelope schema and generated references are identical.

### Fixed

- **Second documentation accuracy pass (PR #180):** every count in the tree was re-measured
  against the code and corrected in both languages. `docs/reference/cli.md` and
  `docs/guides/cli-workflows.{md,vi.md}` still advertised `74` and `65` catalogued commands (now
  the measured `75`); `docs/ROADMAP.{md,vi.md}` quoted `74` in its `0.2.7` section; five pages
  carried three different `mypy` module counts (`244`/`263`/`273`, now the `279` that
  `mypy --strict` reports); `docs/development/workspace.{md,vi.md}` reported `272` unit modules,
  `30` contracts, `11` tooling modules and `336` test modules (now `275`/`31`/`13`/`341`);
  the `tests/` table in `testing.vi.md` totalled `339` (`341` now, with `tooling` at `13`);
  `verification.{md,vi.md}` said `38` legacy redirects (now the `44` in `web/astro.config.mjs`)
  and `#66–#177` (now `#66–#179`); the MCP surface was written as `12 tools + 1 resource` across
  both READMEs, both docs indexes, the FAQ, installation and the MCP guide, and as
  `eight remote tools` in `mcp.vi.md` (now `12 tools, 4 resources, 3 prompts`, matching the
  registrations in `integrations/mcp/server/`); `cli.md` claimed `10` advertised tools per run
  (now `12`); `releasing.{md,vi.md}` still said `four` documentation checks (now `eight`); and
  `docs/development/workflow.{md,vi.md}` omitted `check_i18n_coverage.py` from the `docs` gate.
  The Vietnamese "independent re-verification" paragraph had an i18n sentence spliced into it
  mid-clause; it moved back into the "current state" paragraph it describes. Three page titles
  still dated themselves to the `0.2.4` baseline although their content describes the current
  tree (`docs/guides/python-sdk.{md,vi.md}`, `docs/reference/limits.{md,vi.md}`,
  `docs/guides/gofile-api-compatibility.{md,vi.md}`); they now say `0.2.6`, keeping the audit
  date where the audit evidence lives. `docs/guides/migration.{md,vi.md}` gained the missing
  `0.2.5` → `0.2.6` section (features only, no action required) and its title now ends at
  `0.2.6`.
- **Vietnamese CLI catalog rows that said nothing (PR #180):** `tools/quality/cli_help_vi.json`
  mapped `18` option help sentences to the positional-argument wording, so
  `docs/reference/cli-options.vi.md` documented `--deadline`, `--json`, `--no-color`, `--proxy`,
  `-t/--timeout`, `--auth-mode`, `--token-file`, `--resume`, `--refresh-links`,
  `--include`/`--exclude`, `--min-size`/`--max-size`, and the `--retries` semantics as
  `Tham số vị trí.` ("Positional argument.") in `33` rendered rows. Every row now carries a real
  Vietnamese sentence, and `tools/quality/scan_vi_cli_reference.py` fails when an option row —
  a `####` heading that names a flag rather than a positional argument — still shows the
  placeholder. The earlier scan only rejected English-looking lines, which the placeholder passed.
- **Documentation audit (PR #149):** the docs tree was re-measured against the code and
  corrected. `README.md`/`README.vi.md`, `docs/development/architecture.{md,vi.md}`,
  `testing.{md,vi.md}` and `workspace.{md,vi.md}` had drifted to three different module counts
  (`244`/`292`/`323`); they now report one measured set (`275` runtime modules in `45` packages;
  `336` test modules — unit `272`, contract `29`, security `21`, integration `14`) and a new
  contract test fails when the numbers stop matching the tree. `CITATION.cff` moves from `0.2.4`
  to the released `0.2.6`, the `0.2.6` changelog/roadmap dates now match tag `v0.2.6`
  (`2026-12-25`), `docs/ROADMAP.{md,en.md}` gained the unreleased `0.2.7` section, the two doc
  indexes and `docs/llms.txt` link the Free vs Premium and Gofile API audit pages that were
  reachable only from the sidebar, `docs/guides/operations-and-queue.{en,vi}.md` documents
  `gft webui`, `docs/development/workspace.{md,vi.md}` documents the `web/` site and the missing
  `static.yml` workflow, `gft commands`/`gft examples` now list `webui`, and the missing spaces
  after numbers in `docs/reference/cli-options.vi.md`, `README.vi.md` and three more VI pages are
  gone.

### Added

- **Published counts are gated in prose too (PR #180):** `tools/quality/check_site_stats.py` used
  to compare only the four landing-page counters and the two badges. It now also scans the prose of
  every tracked documentation page in both languages and fails when a quoted number drifts from the
  repository: catalogued commands, runtime modules, test modules (`341`), the MCP surface
  (`12`/`4`/`3`), the redirect table in `web/astro.config.mjs` (`44`), and the measured Vietnamese
  message coverage (`602/602` static, `272/272` templated). Lines that quote a dated release or a
  baseline checkout are skipped, because they record what was measured then; `CHANGELOG.md`,
  `layout-map`, the audit snapshots and the PyPI inputs are out of scope. Eight contract tests in
  `tests/contract/docs/test_docs_guard.py` cover the new scans (stale count, historical skip,
  coverage ratio, page scope, the repository itself passing, plus placeholder detection, the
  positional exception, and the reporting path), so a stale sentence or a placeholder row now
  fails `tools/dev.py check` instead of shipping.
 (catalog `72` → `74`):** `link-info` describes a share
  URL or content code completely offline — kind, extracted code, canonical
  `https://gofile.io/d/CODE`, host, trailing segments — and rejects another host, scheme, or
  shape as `INVALID_INPUT`, so a caller validates its input before spending a request;
  `update-check` makes one fixed HTTPS request to `https://pypi.org/pypi/gofile-tool/json` with
  redirects refused, compares the published release with the installed package (pre-release aware
  and tested against `0.2.10` vs `0.2.9`), never echoes the response body, and maps a redirect or
  transport failure to `NETWORK_ERROR`, a missing project to `NOT_FOUND`, and a malformed document
  to `SCHEMA_ERROR`.
- **`doctor --fix-plan`, `serve --bind-test`, and `env --diff FILE`:** `doctor --local --fix-plan` adds `data.fix_plan` with one entry per failing advisory check and the commands that would resolve it (container/WSL2 for an unsupported platform, a writable `-o`, `gft env --json` for a bad proxy, dropping `--browser-no-sandbox`, installing the `quickjs` extra); it never runs them, and `--fix-plan` without `--local` is `INVALID_INPUT`. `serve --bind-test` is the readable spelling of `--serve-requests -1`. `env --diff FILE` (or a bundle directory) compares the current configuration with a previous `support-bundle` `environment.json` and reports `changed` / `added` / `removed` dotted keys with `identical` and `differences`; a missing report is `NOT_FOUND` and a file that is not an environment report is `SCHEMA_ERROR`.
- **`gft mcp --list-tools` and `gft history --export FILE`:** `--list-tools` builds the server from the same flags and prints the tools, resources, resource templates, and prompts that the policy would publish — `2` tools and `3` prompts under the local-only policy, `10` tools, `3` resources, and the `gofile://content/{code}` template once the read-side grants are on — then exits without a transport. `history --export FILE` writes the joined matches as JSON Lines to a create-only file (existing path → `COLLISION`, symlink → `UNSAFE_PATH`, missing directory → `NOT_FOUND`) and reports the file, byte count, and line count in `data.export`.
- **Bare `gft` on a terminal prints the overview:** the red `FAILED · gft` panel with
  `COMMAND is required` is gone from interactive use — `gft` alone now prints the command
  groups, a four-line `NEXT STEPS` block, and the quick-start footer, then exits `0`. The text
  is sliced out of the generated parser help, so it cannot drift from `gft -h`, and only the
  shared flag dump is dropped. Piped or redirected, a bare invocation is still
  `INVALID_INPUT` (exit `2`) with the same envelope, so a script that loses its command keeps
  failing loudly.
- **`error.suggestion` now fits the failure:** `GofileError` accepts an optional per-error
  suggestion that overrides the code-wide table entry, and two misleading hints use it.
  `gft check --execute` without a byte ceiling said only "check the arguments … for example
  --max-files"; it now says to add `-b/--max-bytes N` or `-U/--unlimited`, naming the offline
  preview default. A missing `TARGET` no longer repeats the `--max-files` hint either: it names
  the command form (`gft info TARGET`) and the accepted target shapes. Both are documented in
  `docs/reference/automation-contract.{md,vi.md}`, whose `error` table also gained the
  `error.suggestion` row it had been missing, and in `docs/reference/cli.{md,vi.md}`.
- **`gft mcp --bind-test`:** binds the HTTP host/port once, prints the outcome as JSON, and exits without starting a transport — the way to answer "is this address free?" before wiring a client; a busy port prints `ok: false` with the OS error and exits `2`.
- **`gft skill list` and PowerShell completion:** `skill list` reports each bundled skill file with
  its size and SHA-256 (and any missing file) without touching a token; `gft completion powershell`
  emits a `Register-ArgumentCompleter -Native` script alongside the `bash`/`zsh`/`fish` ones.
- **`gft mcp` (catalog `68` → `72`):** the bundled MCP server is reachable from the main
  executable — every argument is passed through unchanged, so `gft mcp --read-root ./data` is
  `gft-mcp --read-root ./data`, and `gft help mcp` renders the server's own option surface
  (`launcher.build_parser`, extracted from `launcher.main` and pinned to `prog="gft-mcp"`).
- **Three offline introspection commands:** `gft version` reports the
  package version, the installed distribution version (with `distribution_metadata_stale` when
  the metadata disagrees with the running package), interpreter, platform, executable, install
  path, entry points, and which optional extras are importable; `gft env` reports the resolved
  configuration a run would use — credential *source* rather than value, policy / profiles /
  plugin-allowlist / cache paths with existence, XDG roots, the proxy reduced to
  `scheme://host:port`, active language, policy-bypass and `NO_COLOR` state, and which
  `GOFILE_*` / `GFT_*` / proxy variables are set; `gft support-bundle -o DIR` writes
  `version.json`, `environment.json`, and a `manifest.json` carrying each file's byte length and
  SHA-256, refusing a symlinked destination (`UNSAFE_PATH`) and a non-directory destination
  (`COLLISION`) and never including credential bytes, file contents, or remote metadata. All
  three run before any client is built, so they need no token and reach no endpoint.

### Fixed

- **`tools/quality/check_links.py` — the docs-site crawl is now a tool:** the review that found
  11 dead `/vi/go/<channel>/` URLs ran as throwaway code; it is now a stdlib-only script plus
  `.github/workflows/check-links.yml` (`workflow_dispatch` only, never a PR gate). It reads the
  published sitemap, then every page, every same-site target, and (with `--external`) every
  off-site target, and names the page that links each failure. Failures are split by what they
  need: a page that is not `200` (deploy), an internal `404` (content), and `403`/`429` from a
  host that filters robots (counted as blocked, never fatal). A `404` is re-checked once with a
  browser User-Agent, and hosts that answer `404` to every automated client (`crates.io`,
  `npmjs.com`) are reported as unconfirmable unless `--strict-404` is passed. `--plan` rehearses
  the sequence offline, `--json`/`--output` produce the artifact, and the exit codes are `0`
  clean, `1` broken, `6` sitemap unreachable. Links whose death the docs already record
  (`tools/quality/link-ignore.txt`, seeded with the six deleted GitHub projects from the
  ecosystem snapshot) are reported as documented dead rather than failing the run, and an entry
  that resolves again is named as stale.

- **Ecosystem snapshot carries its link rot:** re-checking every external link in the docs
  (`432` targets) found `6` GitHub projects in `docs/ecosystem/gofile-projects.{md,vi.md}`
  that no longer resolve; the snapshot was taken on `2026-12-15` and keeps its rows, so the
  page now lists the six dead `owner/name` links with the `2026-12-20` check date and reports
  that the other `414` answered `200` (the rest were bot blocks, not missing pages).

- **Vietnamese launch links no longer 404 (docs site):** every page outside the docs
  collection published an `hreflang="vi"` alternate and a "Tiếng Việt" switcher entry for
  `/vi/go/<channel>/`, which did not exist — 11 dead URLs (one per launch channel) handed to
  search engines and to anyone using the language switch on a redirect page. The channel
  whitelist now lives in `web/src/launch-channels.ts`, the redirect body in
  `web/src/components/ChannelRedirect.astro`, and `/vi/go/<channel>/` renders the same
  redirect as `/go/<channel>/`; `web/npm run build` emits both sets.

- **Stale compatibility claims:** `docs/guides/gofile-api-compatibility.{md,vi.md}` said
  `POST /accounts/{accountId}/resettoken` had no calling code, while `gft reset-token` has called
  it since `0.2.4`; both pages now describe the `--yes` gate. `docs/reference/cli.{md,vi.md}`
  advertised `65` catalogued commands while the catalog held `68`, and the landing pages kept
  `68` after three commands were added.

- **Runtime audit of every command (68 commands driven end to end), second pass:** a
  missing local path and an unreadable local path were reported as bad arguments.
  `FileNotFoundError` now maps to `NOT_FOUND` (exit `3`) with the path named, and
  `PermissionError` maps to `FILESYSTEM_ERROR` (exit `6`), so `gft verify nosuch.bin`
  no longer tells an agent to fix its arguments. An envelope for a rejected argument
  list now names the command it came from: `gft skill list --json` reported
  `command: null`, now `skill`. Both changes are documented in
  `docs/reference/automation-contract.md` (+ `.vi.md`) and the error-code catalog.

- **Runtime audit of every command (68 commands driven end to end):**
  - `gft queue` now emits **envelope v1** and accepts `--json`, like every other command; the
    action payload moves under `data.result` with `data.action` and `data.queue_schema_version: 1`
    beside it, and a terminal without `--json` prints a job table (`list`) or key/value lines
    instead of one unwrapped JSON document. Queue errors carry the full error object
    (`retryable`, `http_status`, `api_status`, `suggestion`) instead of `code`/`message` only.
  - `gft plugin list|verify` accept `--json` (previously `unrecognized arguments: --json`), render
    on a terminal, and `gft plugin install MISSING.py` reports `NOT_FOUND` (exit `3`) instead of a
    generic `INVALID_INPUT`.
  - `gft sign` and `gft verify-sig` name the real problem for a binary or malformed manifest:
    `INVALID_INPUT` naming the UTF-8 JSON requirement instead of `'utf-8' codec can't decode byte
    0xbc …`, and `SCHEMA_ERROR` with the JSON error's line/column instead of a bare parse failure.
  - `gft check` reports `command: "check"` in its envelope (it said `"check-downloads"`, a name
    that does not appear in `gft commands`).
  - `gft clean-locks DIR` reports `NOT_FOUND` when `DIR` does not exist; a typo previously swept
    the per-UID runtime lock directory and reported success.
  - The `error-notFound` hint no longer prints the literal placeholder `https://gofile.io/d/CONTENT_ID`
    in a live message, and the `NOT_FOUND` suggestion covers local paths as well as content IDs.
- **Landing pages no longer show zero.** The stat counter wrote `0` and relied only on
  `requestAnimationFrame`, which is paused in background tabs and skipped by non-rendering
  renderers, so every published snapshot showed `0` for all four figures; a timer now settles the
  final value. Published counts corrected: `68` documented commands (was `65`), `3,419` tests
  (was `3,319`), `74` documentation files (was `75`), `1..1024` file workers (was `1..256`, which
  is the upload-worker bound), and MCP `12 tools, 4 resources, 3 prompts` (was `10 tools + 1
  resource`). `tools/quality/check_site_stats.py` now gates the derivable counts in `tools/dev.py
  check`, so a stale figure fails the gate instead of shipping.

### Changed

- **Manual-web error hints (PR #142):** `error-notFound` and a bare `HTTP 404` now
  explain that one answer covers a mistyped id, a deleted id, and a folder the expiry
  policy already emptied, then point at `https://gofile.io/d/CONTENT_ID` for a manual
  check and `gft tree --json` for what the current token can still reach;
  `error-field`/`error-contentsId`/`error-tags` name `gft schema` and offer the web UI
  as the fallback while accepted values are unclear. Neither hint echoes the response
  body, and both are translated into Vietnamese through the segment catalog.
- **Documentation register pass:** `docs/development/layout-map.md` (+ `.vi.md`), the upload
  guide (`X.md`/`X.vi.md`) and the operations guide state the naming and local-state rules in
  maintainer register — "names a domain role rather than an implementation state", "retained per
  source digest", "completes the same local-state hygiene" — instead of the colloquial phrasing
  used when the rules were first written. No rule, path, or default changed.

### Fixed

- **Generated CLI reference in both locales (PR #175):** `docs/reference/cli-options.vi.md` is now
  rendered by `tools/quality/generate_cli_reference.py --locale vi` from the same runtime parsers as
  the English catalog, with the Vietnamese wording in `tools/quality/cli_help_vi.json`. The
  hand-maintained file had fallen `15` flags behind (`--root`, `--size`, `--md5`, `--limit`,
  `--export`, `--bind-test`, `--config-file`, `--platform`, `--every`, `--at`, `--unit-name`,
  `--local-dir`, `--diff`, `--fix-plan`, `--count`), still listed the pre-`history`/`daemon`/
  `schedule-recipe` command set, and repeated English group headings (`positional arguments`,
  `options`, `terminal presentation (JSON is unchanged)`) in six parser sections; both catalogs now
  carry the same `249` option blocks in the same order, and a missing translation fails generation
  and the `docs-generate` check instead of shipping English prose.
- **Options with no help sentence (PR #175):** `39` catalog entries rendered the `Positional
  argument.` placeholder — including `--max-files`, `--recursive`, `--refresh-links`, `--queue-dir`,
  `--auth-mode` and every `gft queue` limit — because the secondary parsers registered those flags
  without `help=`. They now state what they do, so the never-generated `gft queue`, `gft plugin`,
  `gft profile` and `gft skill` catalogs stop being silent placeholders.
- **Documentation currency pass (PR #175):** `docs/development/verification.{md,vi.md}` reports the
  measured `3569 passed, 5 skipped` gate, the `#66–#174` PR range, the on-demand deployed-site crawl
  totals, and the both-locale reference check; `docs/development/testing.{md,vi.md}` no longer stops
  at `#97–#138`; `docs/guides/troubleshooting.{md,vi.md}` documents `gft env --diff` next to
  `support-bundle` and drops a duplicated "and"; the landing counters and `docs/index.{md,vi.md}`
  badge move to `3569`.

### Fixed

- **`--proxy socks5://` reported as broken is stale (PR #176):** issue #162 is closed as already
  implemented. `PySocks>=1.7.1,<2` ships as a core runtime dependency, `tests/fixtures/proxy.py`
  serves a real SOCKS5 fixture that `tests/integration/test_simulator.py` drives end to end, and a
  dead proxy port now surfaces as `NETWORK_ERROR` (connection error) rather than an opaque failure.
  `docs/ROADMAP.{md,vi.md}` lists it under closed items instead of the help-wanted list.

### Security

- **docutils security pin (PR #176):** the release toolchain lock
  (`constraints/release-py313-linux.{in,txt}`) moves `docutils` from `0.23` to `0.23.1`, the first
  release that fixes GHSA-c3cf-rq9c-2hg9 (CVE-2026-144963, high) and GHSA-v94f-35v7-v735
  (CVE-2026-144966); the pin is stated in the input file because Dependabot tracks it there, and
  `pip install --require-hashes -r constraints/release-py313-linux.txt` still resolves.
- **MCP startup diagnostics redact credentials (PR #176):** the launcher prints why a policy or
  server startup failed, which is how an operator finds a missing scope, root, or token. That text
  now passes through `launcher_policy.redact`, so a bearer value, a `token=`/`password=` pair, or
  proxy userinfo is replaced with `<redacted>` before it reaches stderr, while ordinary prose such as
  "token file must not be a symlink" stays readable. `SECURITY.md` records how both open CodeQL
  `high` alerts were triaged.

## 0.2.6 — 2026-12-25

### Added

- **Documentation sync (PR #138):** developer docs now list the complete
  `tools/quality` inventory and both language scanners of the `docs` gate
  (`scan_vi_cli_reference`, `scan_doc_pairs`); verification counts refreshed
  (`273` runtime modules, `86` Markdown files); the pack-upload guides,
  CLI reference and architecture map document the owner-only resume journal
  (`0600` file / `0700` dir, POSIX best-effort) and the plain/Rich
  `resumed: N/M parts skipped` output line.
- **Quality gates & resume polish (PR #137, issues #128, #130–#132):**
  `tools/dev.py check` now runs the Vietnamese help-line scanner plus a new
  EN/VI pair-parity scan (`tools/quality/scan_doc_pairs.py`, English-only PyPI
  inputs allowlisted); plain and Rich `pack-upload` output gain a
  `resumed: N/M parts skipped` line whenever the resume journal reused parts
  (JSON output unchanged); pack resume journals are owner-only on POSIX
  (`0600` file, `0700` state dir, re-tightened on every append, best-effort).
- **Vietnamese CLI reference audit (PR #119, issue #86):** the seven option help
  lines in `docs/reference/cli-options.vi.md` that still fell back to English
  (`-v/-V/--version`, `--max-rps`, `--replace`, `--repo-action`,
  `--lifecycle-action`, and the two skill-section options) are now translated in
  matching phrasing; new `tools/quality/scan_vi_cli_reference.py` flags any
  English-looking help line (whole file or first parser section) so the
  reference keeps reading as one language.
- **`pack-upload` resume journal (PR #118, issue #81):** every completed part is recorded in
  an append-only per-source journal under `state_dir()`, and re-running the same file
  re-verifies each recorded part (spec size, fresh source SHA-256, live remote check) and
  skips the ones that still match instead of re-uploading them — an interrupted pack now
  costs only the missing parts. The journaled pack folder is reused so re-uploaded parts and
  the fresh manifest stay together (the previous manifest is dropped first, and a stale
  remote copy is deleted best-effort before its re-upload). Journal writes are best-effort —
  a full or unreadable state dir never fails an upload — malformed or foreign entries are
  ignored, single-pass packs never journal, and the result gains `resumed_parts`.
  `--no-resume` restores a fresh full upload.
- **`pack-inspect` compression summary (PR #117, issue #84):** when the manifest records
  per-part codecs, `--json` gains `compression` (`parts_compressed`, `codec_counts`,
  `total_size`, and `wire_bytes` only once every compressed part records its wire size —
  never estimated or zero-filled) plus a `parts` list whose entries carry `codec` and
  `wire_size` when present; `pack-upload` now persists `wire_size` per compressed part so
  real wire savings become visible. Plain and Rich renderings print a single
  `compression: N/M parts (…) · wire X of Y` mention; manifests without codecs keep their
  exact previous output.
- **`gft reset-token` (PR #116):** the last undocumented account endpoint is now live —
  `POST /accounts/{accountId}/resettoken` revokes the current owner token immediately
  (two-step: resolve the account id, then POST; the response issues no replacement, so a
  guest account becomes unrecoverable while registered accounts must sign in again).
  Exposed as `gft reset-token --yes` (destructive-confirmation gate + success warning),
  `Gofile.reset_token()` and `AsyncGofile.reset_token()`; loopback wire tests pin the
  route, empty body, bearer auth and token redaction. MCP/web deliberately unchanged.
- **Free vs Premium account guide (PR #115):** a new tested guide (`docs/guides/free-vs-premium.{en,vi}`)
  records the official tier limits (ephemeral ~10-day storage, 100 GB / 30-day per-IP traffic,
 10,000-content cap, subscription vs pay-as-you-go pricing), which `gft` commands work on which
  tier (including the Premium-only endpoints: listings, search, copy, move, import, direct links),
  the observed 429 behaviour at `--segments ≥ 32`, and a same-host guest-vs-premium performance
  table from the 2026-12-23 live session; registered in the site sidebar (EN+VI).
- **Tier-aware diagnostics for free vs Premium accounts (PR #114):** `gft account` now
  appends a warning on guest/standard tiers (ephemeral ~10-day storage, 100 GB / 30-day
  per-IP traffic, 10,000-content cap, and the Premium-only API operations), `gft quota`
  reports the pay-as-you-go credit balance and rates on premium accounts while clearing
  the free-tier reference fields, and `error-notPremium` / `error-limits` messages now
  name the likely cause (Premium-only operation, or quota exceeded — see `gft quota`).
- **Documentation batch (PRs #71–#79, #90–#91, #99, #111–#113):** migration
  examples from other Gofile uploaders, a Termux/Android FAQ entry, the Homebrew
  install/upgrade section, a `gofile-tool` vs raw `curl` automation section,
  one-page shell recipes (`upload-folder`, `download-links`, `rotate-tokens`),
  pack-upload size-limit FAQ answers, refreshed quickstart/upload-bar
  recordings, accessibility alt text, and the post-`0.2.5` docs refresh with
  tightened skill and Docker wording.
- **Response-shape contract for the experimental recycle/restore endpoints (PR #107):**
  nine pinned fixtures assert how upstream-shaped responses (`error-notFound`, rate limits,
  5xx, unrecognized statuses, success envelopes) map to the stable `GofileError` codes the
  CLI publishes, and that server-controlled text never leaks into a message — the response
  half of analysis item 3, complementing the request fixtures in `test_management_wire.py`.
- **Legacy `sse` transport for `gft-mcp` (PR #106):** `--transport sse` serves the
  Server-Sent Events transport (`GET /sse`, `POST /messages/`) for older MCP clients with
  the same bind policy, preflight, DNS-rebinding protection, and `--http-token-file` bearer
  guard as `streamable-http`; `--path` defaults to `/sse` on that transport.

- **`gft daemon` (PR #110):** stage 2 of the upgrade analysis — a single long-lived loop over a `.json`/`.toml` job list (`version: 1`: unique `name`, exact `command` argv, `interval`, optional `timeout`): each due job runs as a subprocess (resolved through the running interpreter, so `gft` needs no `PATH` entry), every run appends to `$XDG_STATE_HOME/gofile-tool/daemon/journal.jsonl`, `gft daemon status` summarizes runs/failures/last entry per job, and SIGTERM/SIGINT stop the loop cleanly after the current pass. No process management, no service files — pair with `schedule-recipe` for per-command timers; documented with tested examples (EN+VI).
- **`tools.quality.benchmark_rate` (PR #109):** publishable `--limit-rate` conformance measurement (analysis item 4.4) — a loopback download under a low ceiling asserts that no full one-second window carries more than `rate × 1.2` bytes and exits non-zero on a violation. Sample run on this workspace: peak window exactly `1.00×` the `512 KiB/s` ceiling, averages ≈98.3% of the ceiling, `violations: []`; documented with the local-observation disclaimer in the testing guide.
- **`gft schedule-recipe` (PR #108):** the stage-1 schedule recipes from the upgrade analysis — render verified **systemd** (`.service` + `.timer`), **launchd** (`plist`), and **Windows** (`schtasks` `.cmd`) units for three recurring commands: `doctor` (daily `03:00`), `queue-drain` (every `5m`), and `sync-mirror` (every `15m`; requires `--folder-id` + `--local-dir`). Every recipe embeds a real `gft` command line; the envelope carries the exact install steps and keeps **no state**. Override with `--every` / `--at` (mutually exclusive), rename with `--unit-name`; documented with tested examples in the CLI reference and the workflows guide.
- **MCP progress notifications for the transfer tools (PR #105, closes #87):** a new
  `--progress` flag (off by default) makes `gofile_download` and `gofile_upload` emit
  `notifications/progress` — start, every 10% of real bytes, and completion — when the
  client supplies a `progressToken`. The emitter reads the shared transfer telemetry (the
  same journal as the TUI throughput panel; uploads now record live bytes through
  `GuardedEncoder`), carries no credentials or paths, and leaves every input schema and the
  `GofileToolMCPResultV1` envelope byte-identical.
- **Bearer authentication for the MCP `streamable-http` transport (PR #104):** a new
  `--http-token-file` flag (private `0600` file, same rules as account token files) or the
  `GFT_MCP_HTTP_TOKEN` environment variable makes every HTTP request present
  `Authorization: Bearer <token>`; missing or wrong credentials receive `401` with a
  `WWW-Authenticate` challenge before the MCP application runs. The guard is a pure-ASGI
  middleware (streaming-safe), the non-loopback bind warning now points at the flag, and both
  sources together or the flag on `stdio` are rejected as policy errors. Closes analysis
  limitation #1 (safe remote onboarding).
- **Automatic sweep of stale download-check temp directories (PR #103):** before an `--execute`
  run creates its temporary directory, leftover `gft-download-check-*` directories older than
  24 h (orphans of killed or timed-out runs) are removed age-gated and without following
  symlinks, and the envelope reports the count as a warning; a sweep failure never fails the
  command. This closes limitation #4 of the 2026-12-20 analysis.
- **Experimental labels and the operational-limits table in the CLI reference (PR #102):**
  `gft help restore` / `gft help empty-recycle` and the reference's manage row now state that
  the upstream recycle/restore endpoints are experimental (the runtime warning already existed),
  and section 8 lists the hard caps — worker and segment bounds, the 10,000,000-file job/link
  scan limit, MCP plan/tool bounds, and the 64 KiB pacing-slot read granularity under
  `--limit-rate`.

- **The `auto` token fallback is loud and preflightable (PR #101):** `--auth-mode auto` still
  falls back from QuickJS to the browser as documented, but now prints one `gft-notice:` line
  on stderr the first time it does (the supervisor forwards it after the spinner stops, so
  stdout contracts and the rich spinner stay untouched), and `gft doctor --local` gains a
  `TOKEN_PROVIDER` check that imports QuickJS and evaluates a test expression — a missing or
  broken engine is caught before the first transfer instead of after it.

- **`pack-upload` reports wire-compression savings (PR #97, issue #85):** the JSON result now
  carries a `compression` block — `{enabled, parts_compressed, parts_total, wire_bytes,
  plain_bytes}` — computed alongside the per-part records, without touching the pack manifest
  schema or the plaintext-based progress callbacks. `--compression off` and incompressible
  `auto` runs report `parts_compressed: 0` with real totals so scripts can branch safely.
- **Live upload progress bar in rich mode:** interactive upload runs render a transient
  `rich` progress bar (file count, current file, planned bytes) when stdout is a TTY and
  neither `--stream-json` nor `--json` is active. Progress reaches the terminal over a
  private side channel (the supervised worker writes it; the parent tails it), so the
  JSON/plain envelopes and the `--stream-json` JSON Lines contract stay byte-identical;
  the bar is cleared before the final panel renders.
- **Adaptive wire compression for `pack-upload`:** each part samples its first MiB and, when a
  codec promises a clear win, ships compressed (`deflate` from the stdlib, or `zstd` when the
  `gofile-tool[zstd]` extra is installed) while the manifest records the per-part codec; downloads
  and heals decode back to the plaintext the digests cover, and incompressible content stays raw.
  `--compression {auto,off}` selects the behavior (default `auto`).
- **Pack part uploads now honor the `--retries` budget:** retryable API errors (429/5xx) and
  connect timeouts on pack part/buffer POSTs back off with `Retry-After` and replay within the
  configured attempts, matching the regular upload path instead of failing the whole pack on the
  first transient rejection.
- **`gft cleanup` removes crash-left temp directories:** previews orphaned
  `gft-download-check-*` directories (SIGKILL/power-loss leftovers), deletes only what has been
  idle longer than `--older-than` (default `24h`) with `--apply`, and never follows symlinks.
- **`gft doctor` warns when Gofile's website script changes:** the script SHA-256 from the last
  run is kept under `$XDG_STATE_HOME/gofile-tool`; a changed hash produces one warning with both
  hashes (old → new) before token failures start.
- **rclone integration guide** (`docs/guides/rclone.{en,vi}.md`): the official rclone `gofile`
  backend fed by an exported gft account token, and `gft serve` WebDAV/S3 endpoints for syncing
  Gofile with other rclone services.
- **Troubleshooting playbook for API changes** (`docs/guides/troubleshooting`): a new section 9
  walks through detecting and recovering from website-script/token changes; section 6 now covers
  `gft cleanup`.

### Changed

- **Dependency refresh (PRs #121–#126):** `mypy` 2.5.0, `coverage` 7.18.0,
  `zstandard` 0.26.0, `hypothesis` 6.177.1 and `cyclonedx-bom` 9.0.2 (the
  release SBOM pin is now derived from `constraints/release-py313-linux.in`),
  plus `actions/upload-pages-artifact` 5.0.1 — the full gate stays green on the
  bumped set (3,360 tests, 100% coverage at merge time).
- **Main help output is grouped by area** instead of one mixed `transfer` list: `transfer`,
  `upload and sync jobs`, `archive and pack`, `crypto`, `repo and backup`,
  `serve and controlplane`, and `automation (lifecycle, watch, git-lfs, tui)` now separate every
  flag in `gft -h`; the generated CLI option reference follows the same layout.
- **Friendlier parser errors:** `-v` now aliases `-V`/`--version`; a missing `COMMAND` points at
  `gft -h` / `gft help COMMAND`; an invalid `--timeout` value names the offending value and, when
  a short-flag cluster was meant as a command, suggests it (`gft -tui` → `did you mean gft tui`).

### Fixed

- **Website-token 4-hour window boundary handling:** when a request carrying `X-Website-Token`
  is rejected with `error-notPremium` / `error-token` / `error-wrongToken` (HTTP 401/403), the
  transport now regenerates the token for the previous and the next window (QuickJS `Date.now`
  shim; Chromium init script) and resends before failing, covering client/server clock skew at a
  window boundary instead of reporting a spurious access denial.
- **Progress-bar review hardening (PR #95 follow-up):** the side-channel tail only consumes
  complete lines (a half-written event is never dropped), filenames are Rich-markup-escaped so
  names like `[final].pdf` cannot break the bar, `--no-color`/`NO_COLOR` now apply to the bar's
  console, `finish()` always tears the bar down (even when the worker dies before the envelope),
  an unwritable temp dir can no longer fail unrelated rich commands, and the `/go/<channel>/`
  tracking redirects wait for deferred analytics before navigating away.
- **`--limit-rate` reads one pacing slot at a time and retried bytes stop double-counting
  (PR #100):** while a bandwidth ceiling is active every consume-adjacent stream reads 64 KiB
  per pacing slot instead of 1 MiB, so the wire sees small evenly spaced bursts rather than a
  full megabyte per slot; whole-file downloads tag streamed bytes per destination and roll
  them back when a restart-from-zero truncates the partial, so logical progress can no longer
  overshoot the file size while retries re-download the same range.
- **The rich spinner and the upload progress bar no longer fight over one terminal line
  (PR #98):** interactive transfers showed the supervisor's `Status` spinner and the side-channel
  bar alternating on the same row (two refresh loops, one line). The spinner now stops the moment
  the bar renders its first frame — eventless commands keep the spinner for their whole run — so a
  live transfer shows one stable line from start to finish.

## 0.2.5 — 2026-12-21

### Changed

- **Breaking Python support-policy upgrade:** the project-wide minimum is raised from Python 3.9 to Python 3.11, and the optional MCP extra moves to MCP Python SDK 2.4.x. The last released baseline remains compatible with its original support range; this unreleased branch removes the compatibility shims and CI matrix entries for Python 3.9/3.10. Upgrade guidance must call out the breaking floor explicitly.

### Added

- **MCP tool discovery now publishes a stable `GofileToolMCPResultV1` output schema** for the existing `ok/data` and `ok/error` result envelope. Read-only tools advertise advisory `readOnlyHint`, `destructiveHint=false`, and `idempotentHint=true` annotations; upload and download are not labeled idempotent. These hints do not grant permissions, and the schema intentionally leaves each tool's `data` payload open. No result-envelope fields or tool behavior changed.
- **CLI and MCP version checks use lightweight entrypoints.** `gft --version`, `gofile-tool --version`, `gf --version`, and `gft-mcp --version` avoid importing their full command/server graphs. The local startup measurements in the upgrade evidence are environment-specific and are not a general performance claim.
- **`gft commands --count` prints how many catalogue entries match the active filters** instead of the table — the automation-friendly companion to `--json` for callers that only need a number. Documented in the CLI reference (English and Vietnamese).
- **Complexity ratchet gate:** `tools/quality/complexity_gate.py` joins `tools/dev.py check` (and the CI quality job) and fails when cyclomatic-complexity metrics in `src/gofile_tool` rise above the recorded baseline (`CC>=11: 166`, `CC>=21: 9`, `CC>=31: 1`, worst function `62`, measured with `radon` 6.0.1). The baseline can only be lowered.

- **Two new guides close the last documentation gaps.** `docs/guides/policy-and-guardrails.{en,vi}.md`
  documents `gft.policy.toml` end to end (discovery order, `deny` / `max_bytes_per_run` /
  `require_dry_run_first` / `allow_overwrite`, fail-closed loading, `POLICY_DENIED` exit `3`,
  `GFT_POLICY_BYPASS` auditing) and `docs/guides/downloads.{en,vi}.md` covers the download surface
  (`--segments` / `--resume-segments` / `--adaptive-schedule` / `--region-probe`, the
  content-addressed `--use-cache` cache, rate control and filters). Both pages are wired into the
  README feature table, the site sidebar, `docs/llms.txt` and the documentation index; the
  `cli-workflows` English page regained the sync/mirror/lifecycle examples its Vietnamese
  counterpart already had.

- **`gft pack-heal CODE` repairs a remote `.gftpack` whose shards went missing.** The command plans
  from a fresh inspect (`--dry-run` prints the `{part, state, source}` plan without touching
  anything), then re-uploads every missing shard client-side — the public API has no repair or
  overwrite endpoint: `--source local --source-file FILE` re-slices the intact original and
  verifies each part's SHA-256 before upload, while `--source parity` reconstructs the stripe from
  the pack's own Reed-Solomon parity (RAM-capped by `MAX_PARITY_HEAL_BYTES`; `auto` prefers the
  file). Every attempt is journaled as `{code, part, state}` in `$XDG_STATE_HOME/gofile-tool/gft.heal.jsonl`
  so interrupted heals rerun safely (remote presence is the source of truth), `--yes` is required
  for any mutation, and the post-heal presence check (`--no-verify` to skip) exits `5`
  (`PARTIAL_FAILURE`/`INTEGRITY_ERROR`) while shards are still missing.

- **The README opens with a one-line pitch, a real terminal recording and a 30-second quick start.** The first
  install command moved from line 114 to line 22 of the Vietnamese README; `docs/assets/quickstart.gif` is a
  recording of `gft 0.2.4` running `--dry-run` and `verify` offline. CI and Docker validation badges were added,
  and the technical overview moved to the features section instead of being deleted.
- **Origin story, competitor comparison and credits.** README section 1 explains why the tool exists, section 4
  compares it with the most popular Gofile tools (snapshot 2026-12-15) and states when not to use it, and
  section 5 credits every project that informed the design. `docs/ecosystem/gofile-projects.md` lists all
  `353` verified projects with the collection method and exclusion criteria. Both READMEs are renumbered.
- **`docs/ROADMAP.md`** states the direction after `0.2.4`, what is deliberately out of scope, and how to
  propose a change.
- **`CONTRIBUTING.md` promises a first maintainer response to every new issue within 48 hours**; security
  reports keep the separate 7-day channel in `SECURITY.md`.
- **Full Vietnamese/English documentation parity.** Every guides, development and reference page now exists
  in both languages as `.vi.md` / `.md` twins (16 new pairs), including the CLI reference, the CLI option
  catalog, the automation contract, runtime limits, the layout map and the operations guide. Contract-pinned
  paths (`README`, `ROADMAP`, the PyPI descriptions) keep their exact file names.
- **The documentation site defaults to Vietnamese.** The root locale now serves Vietnamese at `/`, English
  moved to `/en/`, and every old `/vi/...` URL redirects to the same path at the root. The language switcher
  offers Tiếng Việt first; the sitemap and search index follow the new trees automatically.
- **`gft upload --stream-json` emits JSON Lines progress events.** `upload_start`, `file_done` (one per
  file, including skipped resume records) and `upload_done` print as they happen; the final envelope stays
  the last stdout line, so existing envelope parsers keep working and agents can stream per-file progress
  (`--json` is implied while the flag is on).
- **`gft upload --verify-sample PCT` re-downloads a seeded sample after every upload.** The sampled subset
  is deterministic (`--verify-sample-seed`, default `0`), each file's SHA-256 is compared against the hash
  the upload produced, a failed check is retried once, and a still-mismatched sample fails the command with
  `INTEGRITY_ERROR` (exit `5`) after attaching a `verify_sample` report to `data`.
- **Signed upload plans (`--sign-plan` / `--plan-token`).** `upload --dry-run --sign-plan` now includes
  `plan_hash` plus an HMAC-SHA256 `plan_token` (stdlib only, key at `~/.config/gofile-tool/plan-signing.key`,
  mode `0600`); a later `upload --plan-token TOKEN` re-plans the tree and verifies hash, expiry (1 h) and
  tool version before any network call, refusing stale trees with `INVALID_INPUT`.
- **`gft doctor` reports process hardening.** `data.hardening` lists core dumps disabled (unless
  `GFT_ALLOW_CORE=1`), best-effort memory locking, and the secret-wipe helpers; the CLI disables core dumps
  at startup, and buffers holding tokens are zeroized after use.
- **Signed audit records (`keygen --audit`).** A control-plane audit log written while an
  Ed25519 key is configured (`keygen --audit` writes it to the config directory with mode
  `0600`, or `GFT_AUDIT_KEY` supplies the hex key) carries a per-record `sig`;
  `gft audit-verify FILE --verify-pubkey HEX` checks the hash chain **and** every signature,
  which exposes an operator who rewrites the whole chain — hashes recompute, signatures do
  not. Records without `sig` are counted and tolerated unless `--strict` rejects them.
- **`gft upload --idempotency-key [KEY]` replays completed uploads.** The client keeps an
  intent record (`inflight` -> `done`) under `~/.local/state/gofile-tool/intents/`; a retry
  with the same key returns the stored result with a warning instead of uploading twice,
  and an `inflight` intent after a crash re-runs safely. Omitting `KEY` derives one from
  the plan hash, destination, and a 10-minute bucket. Corrupt intent files fail closed.
- **`download --use-cache` reuses a local content-addressed blob cache.** Verified downloads are
  stored under `~/.cache/gofile-tool/blobs/<aa>/<sha256>` (mode `0600`, XDG-aware) and bound to their
  remote file ID; a repeat download materializes the file from disk without touching the network
  (`cached: true` in the record). `--cache-size` sets the LRU quota (default `5 GiB`,
  `GFT_CACHE_MAX_BYTES` overrides it), `gft cache stats|purge` reports or clears the store, and
  `gft dedup PATH... --against-cache` reports which local files already match cached content.
  Downloads run with `--no-verify` never fill the cache.
- **Declarative guardrail policy (`gft.policy.toml`).** `--policy FILE` (default
  `$XDG_CONFIG_HOME/gofile-tool/gft.policy.toml`, then `./gft.policy.toml`) is enforced at a
  single dispatch choke point before any command runs: `deny` refuses listed commands,
  `require_dry_run_first` allows listed commands only with `--dry-run`, `allow_overwrite = false`
  refuses `--force`, and `max_bytes_per_run` caps planned upload/download bytes. Violations raise
  `POLICY_DENIED` (exit 3); `GFT_POLICY_BYPASS=1` overrides with an audit-log record. Unknown keys
  and malformed files fail closed.
- **MCP prompts and local resources.** The MCP server now offers `pre-upload-checklist`,
  `diagnose-failure`, and `safe-delete` prompts (static procedure text, always registered) plus
  three `gft://` resources behind `--allow-resources`: `gft://quota` (account quota),
  `gft://config` (version, active policy, XDG roots — never secrets), and `gft://last-run`
  (newest upload idempotency intent).
- **`download --region-probe` picks the fastest store host at transfer start.** Gofile file
  metadata lists candidate storage servers (`servers`) beside the selected download link; with
  the flag the transfer probes each candidate with an unauthenticated HTTPS round-trip (SSRF-
  safe: single DNS labels under `gofile.io`, no credentials, deadline-aware) and rewrites the
  link host to the lowest-latency one. Probe failures keep the original link; mid-transfer
  failover with `REGION_INCONSISTENT` hash verification stays out of scope until a live-API
  survey confirms cross-store path equivalence.
- **`gft plugin install|list|verify` manages hash-pinned local plugins.** `install FILE`
  pins the file's absolute path and SHA-256 into
  `$XDG_CONFIG_HOME/gofile-tool/gft.plugins.allow.json` (re-install refreshes the pin);
  `verify` re-hashes every pin and reports `ok`/`missing`/`mismatch`; `list` shows the
  built-ins, every `gofile_tool.plugins` entry point, and the allowlist status — only
  hash-verified files are ever loaded, and a corrupted allowlist fails closed with
  `SCHEMA_ERROR`. The `gofile_tool.plugins` entry-point group is now declared in
  `pyproject.toml` with the four built-in storage plugins, and `PluginManifest` gains an
  optional `requires_api` minimum-host-API gate (same major, host minor/patch ≥ required).
- **The TUI gains a one-line throughput panel.** `gft tui` frames now include a rolling
  sparkline of the last 10 seconds of transfer throughput (EWMA), the current rate, an ETA
  while a download is running, and a `segment retries` count fed by `--adaptive-schedule`
  requeues. Transfers record activity to a best-effort journal under
  `$XDG_STATE_HOME/gofile-tool/` (throughput samples, per-file completions, segment
  retries) plus a stale-expiring active-transfer marker; a missing, corrupt, or empty
  journal simply hides the panel.
- **`download --adaptive-schedule` adds a throughput-aware segment scheduler.** The scheduler
  watches rolling segment throughput (5 s windows, EWMA baseline) and shrinks download
  concurrency when a window collapses below 70% of the baseline, growing back additively once
  throughput recovers. A segment that fails or overruns its 180 s deadline is requeued once at
  the back of the line with a fresh deadline instead of failing the whole transfer; only its
  second failure is fatal. The byte-offset map and the HTTP retry budget are unchanged, and the
  scheduler composes with `--adaptive-rate` pacing.
- **Every error envelope carries a `suggestion`.** The `suggestion` field (additive, schema-validated)
  maps well-known failure codes to a short English next step and appears after the message in rich and
  plain output.

### Fixed

- **`gft commands --group` / `--search` print a proper out-of-catalogue message** instead of the lowercased argparse `invalid choice` text when the filter does not match any known group.
- **The optional-extra test `test_async_client_httpx_detection` no longer fails on a plain checkout** — it skips when `httpx` is absent and inspects the import graph only when the extra is installed.
- **Documentation corrections across the tree:** README test-tree counts now match the `323`-module suite, stale `0.2.4` doc headers are re-framed as `0.2.5` (unreleased) with the PyPI baseline called out, `gft commands --count` is documented, the development-gate lists include the new `complexity` task, and unverifiable absolute test-count claims were replaced with re-measurable instructions.
- **Security hardening across the transfer stack.** Region probes refuse redirects outside
  `*.gofile.io`; plan-signing keys with group/other permissions fail closed; `deny` /
  `require_dry_run_first` policy entries are validated against the real command vocabulary;
  plugins compile from the verified source bytes (a writable `__pycache__` can no longer
  substitute bytecode) and never echo raw argv; MCP `gft://last-run` skips symlinked intents;
  a failed `mlock`/`munlock` is no longer reported as OK; pack part staging keeps only the
  basename of manifest-supplied names, so a crafted `../` name from a remote pack manifest
  cannot escape the staging directory (CodeQL path injection).
- **The byte cap covers every path that sends data.** `sync --pull` and bidirectional sync now
  enforce `max_bytes_per_run` against the exact bytes they fetch — both directions share one
  per-run budget instead of each passing the full limit — and archive uploads count both the
  built archive (tar headers, padding, encryption envelope) and the generated `.gftidx`
  sidecar; `pack` parity shards are budgeted before send. Violations report `POLICY_DENIED`
  before any upload starts.
- **Idempotency replays fail closed on visibility.** Toggling `--public` under an existing key
  raises `INVALID_INPUT` (`public mismatch`), a completed key reused for a different plan hash,
  destination, or kind is rejected instead of replaying the old result, and intents stored
  before visibility was recorded are refused rather than replayed blind. Resuming an
  `inflight` key still re-runs but warns that the prior outcome is unknown.
- **Signed plan tokens bind the file that is opened.** Single uploads pass the recheck plan's
  `source_identity` into the descriptor open; recursive uploads forward `expected_plan_hash`
  into `prepare_job`, whose fresh plan must match the token — closing the verify→send window
  (execution re-plans immediately before sending and rejects source drift).
- **Pack-heal safety.** Heal rejects runs that would upload into auxiliary shard-account
  folders, forwards folder passwords to `client.info`, verifies the server-echoed MD5 on both
  buffer upload paths, budgets the honest reconstruction peak, keeps its dry-run preview under
  an auxiliary-shard rejection, and returns `ok: false` when any shard failed.
- **Audit rotation is synchronized with appends.** `keygen --audit --force` takes the same
  sidecar lock as `AuditLog.append`, unchecked `--audit-log` files are named in refusals, and a
  successful rotation warns about them.
- **Download cache correctness.** Cache hits skip `canAccess: false` / `isFrozen` records,
  verify blob SHA-256 while copying, refresh `last_access` (LRU), honor cancellation and the
  caller's absolute deadline, and a locked or full cache database no longer fails an already
  published hit (the touch catches `sqlite3.Error` alongside `OSError`).
- **Progress reporting stays truthful.** Retried segments roll their bytes back out of logical
  progress, parallel files no longer subtract each other's segment bytes, upload completions
  are retained beside download samples, completion events spread bytes over `duration_ms`, and
  a trailing `--stream-json` progress event can no longer mask (or trigger) a `WORKER_ERROR`
  envelope.
- **Adaptive scheduling recovers after a throughput collapse.** The window limit now grows
  when throughput holds or recovers versus the previous window (the old `rate >= baseline`
  check stranded the limit after a collapse), and the 180 s segment deadline starts after the
  adaptive slot is granted so a queued worker no longer spends its budget waiting.
- **Upload sources below a system symlink open on macOS.** `open_source` refused every path with a
  symlinked ancestor, so files under `/var` or `/tmp` (both system symlinks on macOS) failed with
  `Cannot safely open upload source`, including the tool's own temporary archives. Ancestors above
  the parent directory are now resolved once; the parent directory and the source itself are still
  opened without following symlinks, so a parent swapped for a symlink is still refused.

### Changed

- **CI runs Ubuntu and macOS only; Windows is not supported yet.** The runtime uses POSIX
  descriptors (`dir_fd`, `os.pwrite`, `os.fchmod`), so the suite does not pass on Windows; the
  package classifiers now say POSIX (Linux, macOS) instead of OS Independent.
- **Package author metadata names the maintainer.** `authors` is `hieu` instead of the
  placeholder `gofile-tool contributors`; this shows on PyPI from the next release.
- **Releases are published by the `Release` workflow through PyPI Trusted Publishing.**
  `.github/workflows/release.yml` (formerly `release-check.yml`) reruns the suite and the
  reproducible double build on the tag commit, attaches the wheel, sdist, SBOM,
  `PROVENANCE.json`, and `SHA256SUMS` to the GitHub Release, and uploads the wheel and sdist to
  PyPI with an OIDC identity instead of a stored token, with PEP 740 attestations. A manual run
  only packages and verifies.
- **Security reports have a concrete private channel.** `SECURITY.md` now points to GitHub
  private vulnerability reporting instead of an unspecified channel.
- **Community files.** `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1) and GitHub issue forms
  for bug reports and feature requests replace the Markdown bug template.
- **New maintainer commits are signed.** They carry an SSH signature registered on GitHub and
  show as Verified; already-pushed history stays unsigned and is not rewritten.
- **Documentation: every guide re-stamped to the `0.2.5` contract.** Version headers, gate counts,
  and evidence numbers across `docs/` now match the current tree; `cli-workflows` (English) was
  restructured into the ten-section layout its Vietnamese counterpart already used (sync, watch,
  dedup, clone, and lifecycle get their own section); the documentation hub gained a complete
  one-line catalog of all thirteen guides in both languages.
- **Site: hand-crafted motion layer for the docs UI.** Constellation particle canvas and cursor
  spotlight in the hero, 3D tilt + glare on cards, custom gradient scrollbar, compact-on-scroll
  header, back-to-top button, film-grain overlay, gradient link-underline sweeps, Expressive Code
  frame glow, conic hover borders on stats, page-load fade, table-row hover, sidebar active
  indicator, and a custom animated 404 page — all disabled under `prefers-reduced-motion`.

- **Five-minute quickstart guide** (`docs/guides/quickstart.{en,vi}.md`): install → upload one file →
  download it back, with an "Advanced" pointer section; wired into the sidebar, `llms.txt`, and both
  documentation hubs. README and site hero CTAs are unified on "5 minutes" (they previously said
  30 and 60 seconds).
- **Alternative installers**: `pipx install 'gofile-tool[quickjs,crypto,mcp]'` and a Homebrew formula
  (`Formula/gofile-tool.rb`; `brew tap ifprogod/gofile-tool && brew install gofile-tool`).
- **README hardening**: PyPI downloads badge, Discussions link, `01.`-style TOC normalized, the
  documentation-index typo fixed, and the issue-triage commitment tightened from 48 h to 24 h.

### Fixed

- **Site enhancements actually run now.** The inline script executed inside `<head>` before
  `<body>` existed and threw on `document.body`, silently disabling the progress bar, stat
  count-up, scroll reveal, hero canvas, card tilt, and back-to-top button; it now boots on
  `DOMContentLoaded`. The count-up also targets the real markup contract (`.gft-stat-num`,
  `data-count`, `data-suffix`), and the landing stats ship their true values (`64`, `3,151`,
  `100%`, `75`) instead of `0` for readers without JavaScript.
- **Open Graph image restored and refreshed.** `og:image` pointed at a non-existent
  `assets/og/og-default.png`; it now serves the regenerated `assets/og.png` (0.2.5 ·
  Apache-2.0 · no text overlap) with matching `twitter:*` card tags.
- **Custom 404 buttons no longer link to 404s.** They now target the home page, the
  installation guide, and the CLI reference instead of the non-existent `/docs/` and
  `/blog/` routes.
- **Commit attribution is `ifprogod` only.** The local git identity and `.mailmap` map every
  development-sandbox author (`audit-agent`, `hieu`, …) to `ifprogod`.

## 0.2.4 — 2026-12-14

Patch release for a Python built without hard links (Termux on Android). No flag, default, exit
code, file format, or public import path changed.

### Changed

- **`.mailmap` attributes the sandbox commit identity to the maintainer's GitHub account.** The
  commits authored as `gofile-tool local <local@example.invalid>` display as `hieu`; commit SHAs
  and the `v0.2.3` tag are unchanged.

### Fixed

- **The package no longer requires `os.link`.** Importing `gofile_tool` failed with
  `AttributeError: module 'os' has no attribute 'link'` on a Python built without hard links
  (Termux on Android), because `transfers/archive/tar_safety.py` read `os.link` at import time.
  Every no-clobber publication (download `commit()`, tar extraction, envelope encryption, key
  files, storage objects) now goes through `gofile_tool.filesystem.publish.link_noreplace`: it
  hard-links where the platform allows it and otherwise reserves the name with an exclusive create
  before moving the file in, so an existing destination is still never replaced. The reservation
  can expose an empty destination for an instant, which only happens on a build without hard links.

## 0.2.3 — 2026-12-13

First published `0.2.3`. It contains the runtime restructuring, throughput work, test-suite
maintenance, and documentation of the earlier local `0.2.3` builds plus the performance, journal,
reliability, and documentation fixes listed under **Added** and **Fixed**. No existing flag,
default, exit code, or file format changed, and every public import path and name is unchanged;
the additions are `gft job-status --summary` and `gofile_tool.transfers.crypto.read_header`.
Two internal CLI handler modules were renamed (`cli/v030_handlers` -> `cli/command_handlers`,
`cli/roadmap_handlers` -> `cli/expansion_handlers`).

### Added

- **`gft job-status --summary` reports journal counts without decoding the ledger.** The default
  result is unchanged (the whole `directories`, `files`, `inflight` snapshot); `--summary` returns
  `directory_count`, `file_count`, per-state counts (`states`), and `inflight`. The SQLite backend
  answers from aggregate queries and reads no file row: one run against a `1,000,000`-row journal
  took `0.33 s` and `24 MiB` of resident memory, against `1.9 s` and `574 MiB` for the full
  snapshot. The JSON backend still decodes its snapshot, which is capped at `512 MiB`.
- **`gofile_tool.transfers.crypto.read_header` derives a stream key once.** `decrypt_range` accepts
  the result as `header=`, so a caller that reads many ranges of one stream pays the `200,000`
  PBKDF2 rounds (or the Argon2id pass) once instead of once per range.

### Changed

- **Every runtime module of `400` lines or more is now a package.** `27` modules became
  packages (`18` of `400` lines or more and `9` smaller ones whose size or mixed responsibilities
  made them hard to review). The façade (`__init__.py`) re-exports every public name the module
  exposed, so import paths and attribute access are unchanged; the largest part is `369` lines.
  The S3
  gateway handler, the HTTP transport, and the control-plane audit log were split by
  responsibility. `docs/development/layout-map.md` section 5 maps every module to its parts.
- **Large uploads hash SHA-256 and MD5 on two threads.** A source of `8 MiB` or more is digested
  with positional reads on one shared descriptor instead of a single sequential pass. On the
  loopback simulator a `256 MiB` upload takes `1.15 s` instead of `1.74 s`.
- **The source is no longer re-hashed after an upload.** `upload` read and hashed the whole file a
  second time after the transfer. The remote size and MD5 are still compared with the pre-upload
  digest, and the source identity (device, inode, size, mtime, ctime) is still compared with the
  pre-upload snapshot, so a file rewritten during the transfer is still reported as
  `INTEGRITY_ERROR`; only a rewrite that leaves both checks untouched now goes unnoticed.
- **The recursive-upload JSON journal (`transfers/upload_tree/`) checkpoints at most every
  `0.2 s`.** It rewrote and fsynced its whole document after every event; it now batches writes
  and always writes once more when the job ends. An interrupted job resumes from a checkpoint at
  most `0.2 s` behind. The SQLite journal is unchanged.
- **FastCDC scans 64 bytes at a time.** Repository backup chunking is about `1.7x` faster
  (`5.2` to `8.9 MiB/s` on the simulator) and cuts the same chunks, which
  `tests/unit/transfers/test_fastcdc.py` checks against a reference implementation.
- **Every test module now covers one package or one feature.** The `13` cross-package suites of
  `0.2.3 beta thử nghiệm 5` (`tests/regression/`, now removed) and `5` multi-theme unit suites were split into modules
  that sit beside the runtime code they exercise. `tests/unit/` has `231` modules, `tests/contract/`
  `28`; `tests/security/` (`20`) and `tests/integration/` (`12`) stay flat. `tests/unit/i18n/`
  holds the `i18n` tests beside the package. The suite is `2,595` tests.
  `docs/development/layout-map.md` section 4 maps every split.
- **No test module is `400` lines or longer.** Ten modules that were still too long were reduced:
  eight were split by feature and two moved their largest block into a helper module (`291` test
  modules in `32` groups). The test doubles shared by the new modules moved to `tests/support/`.
  The golden lists of the layout contract moved to `tests/contract/layout/golden.py`.
- **Optional-extra imports are guarded.** A test module that imports `mcp` (or a gofile_tool module
  that imports it) calls `pytest.importorskip("mcp")` first, so the suite passes on the Python 3.9
  CI job, where the `mcp` extra cannot be installed.
  `tests/contract/tooling/test_optional_dependency_guards.py` enforces this for every optional extra.
- **Package façades no longer re-export imported modules.** The `26` façades re-exported `324`
  stdlib, typing, and third-party names that the former single modules happened to import, so that
  `monkeypatch.setattr("gofile_tool.transfers.pack.os.replace", ...)` kept working. `309` of those
  alias imports were removed (`303` from `23` façades, `3` from `client/__init__.py`, and `3` from
  `controlplane/__init__.py`), and tests patch the imported module itself. The façades now
  re-export the package's own API and first-party names; `client/__init__.py` still imports `os`,
  `Any`, `Optional`, and `Union`, which its own signatures use, and `controlplane/__init__.py`
  still imports the `11` stdlib and typing names that its own code uses.
- **Two internal handler modules lost their release labels.** `cli/v030_handlers` is now
  `cli/command_handlers` and `cli/roadmap_handlers` is now `cli/expansion_handlers`; the local
  variables and test names that carried the same labels were renamed with them.
- **The public SDK surface is documented.** `Gofile.info`, `delete`, `download`, `upload`,
  `upload_tree`, `manage`, and every `AsyncGofile` method now carry a one-line docstring.
  `AsyncGofile` reads `gofile_tool.api.transport.API` at call time, like the synchronous
  transport, so overriding the package attribute redirects both.
- **Every public definition of the internal modules now has a docstring.** `344` functions,
  classes, properties, and protocol members in `112` modules were undocumented; each now carries a
  one-line docstring. Protocol and `@overload` stubs keep their `...` bodies.
- **The runtime limits are documented in one place.** `docs/reference/limits.md` lists every
  numeric cap, range bound, and buffer size with the module that defines it, including
  `MAX_TOTAL_SHARDS = 255`, the Reed–Solomon stripe ceiling that was missing from the
  documentation. `tests/contract/docs/test_limits_reference.py` compares every documented value
  with the source and fails when a `MAX_*`, `MIN_*`, or `DEFAULT_MAX_*` constant is undocumented.
- **Promotional adjectives were removed from the user documentation.** "siêu nhẹ", "toàn diện",
  "gọn nhẹ", and "lightweight" were dropped; the sentences keep the measured facts (`~80 ms`,
  `64 MiB`). The wording of `--upload-region fastest` is unchanged.
- **The two extraction budgets share one constant.** `transfers/archive/tar_safety.py` defined
  its own `64 GiB` literal; `DEFAULT_MAX_TOTAL_BYTES` is now
  `hardening.DEFAULT_MAX_EXTRACTED_BYTES`, so `ExtractionBudget` and
  `SafeTarExtractor.extract_all` use one default.

### Fixed

- **Archive extraction syncs a batch of members at a time.** `SafeTarExtractor` used to `fsync`
  every member before publishing it, and a directory cache that held the descriptor limit open made
  a large archive fail with a misleading `Symlink or non-directory target blocked` message once the
  process ran out of descriptors. Extraction now keeps at most `64` members pending, syncs the
  batch, and publishes its members in arrival order (an unpublished member is discarded when the
  batch fails); a directory open that hits `EMFILE`/`ENFILE` publishes the pending batch and
  retries. `transfers/archive/sync_batch.py` picks the sync strategy per batch: one `fsync` per
  member for the first batch, then one `os.sync()` per batch while a timed probe shows it costs no
  more than per-member `fsync`. Extracting `100,000` members on the scratch filesystem took
  `66.15 s` before, `54.83 s` with the descriptor fix alone, and `21.55 s` with batched sync; peak
  resident memory stayed at `122 MiB`.
- **Worker pools no longer submit every task at once.** `hash_tree`, recursive-upload preparation,
  and the `sync` push phase used `Executor.map`, which queues one future per item before the first
  result is consumed. They now use `transfers/pool.py::windowed_map`, which keeps at most
  `4 x workers` futures in flight and still yields results in order.
- **The sync hash cache uses one SQLite connection and hashes misses on the worker pool.** It opened
  and closed a connection for every lookup, pruned by loading every cached path, and hashed
  serially. Lookups now run on the calling thread against one WAL connection (closed by the
  caller), only misses are hashed on a pool of at most `min(workers, cpu_count, 32)` threads, and
  each miss is reopened and must still have the identity seen at lookup (`INTEGRITY_ERROR`
  otherwise). On `2,000` files of `1 MiB` (two runs on the 2 vCPU sandbox) a cold pass took
  `7.3-8.7 s` serially and `3.6-3.7 s` with four workers, and a warm pass stayed at `0.15-0.18 s`;
  sixteen workers gained nothing (`3.6-3.7 s`).
- **The SQLite journal answers existence and partial reads without loading the ledger.**
  `has_state()` is one `meta` lookup, `read(file_paths=...)` loads only the named file rows, and
  `job-reconcile` reads the inflight markers first and then only the rows they name, so reconciling
  a ten-million-file journal no longer materialises it. A new upload job detects an existing
  journal with `has_state()` instead of decoding it to raise `COLLISION`. `write` replaces the rows
  it is given and leaves every other row untouched.
- **A durable upload job computes its binding without building the canonical JSON string.** The
  binding digest is fed to SHA-256 in chunks, so the peak of a `200,000`-file job is
  `510-512 MiB` (about `2.6 KiB` per file) instead of the `3.1 KiB` per file (about `605 MiB`)
  the limits reference used to quote, while the memory held after hashing stays at about
  `2.1 KiB` per file. The per-file records are dropped from the job once the journal has been
  validated, and a file the ledger marks done is verified against the size and MD5 in its
  ledger row.
- **Every top-level transfer starts from a fresh AIMD window.** The client created one window on
  its first use and kept it for the life of the process, so a transfer that followed a throttled
  one inherited the reduced window. Each top-level transfer (`download`, recursive `upload`,
  `repo backup`/`restore`, `pack-upload`/`pack-download`, `sync`) now calls `start_transfer()` and
  gets a window sized for its own concurrency.
- **Encrypted range reads derive the key once per file.** `RemoteVirtualFile` re-read the
  `GFTENC01`/`GFTENC02` header and re-derived the key for every range request and every `4 MiB`
  window of a relayed `GET`. It now keeps the header the catalog already fetched, derives the key
  on first use under a lock, and passes it to `decrypt_range`.
- **Documentation matches the code.** The runtime-module and test-module counts, the line counts of
  `docs/development/layout-map.md` section 5, the `repo backup` result keys (`ok`,
  `uploaded_plain_bytes`), the `transfer_window` contract, and the measured planning and
  `job-status` memory figures are current; `SKILL.md` calls `gft tui` a dual-pane Rich dashboard
  with an interactive prompt; and `docs/reference/cli.md` records that a guest account also gets
  `401 error-notPremium` for `copy` and `search`. The READMEs no longer understate `gft check`: it
  reads up to `1,000,000` list entries (not `1,000`), accepts `--retries 0..100` (not `10`), and
  defaults `--max-files` to `10,000,000` (not `100,000`).
- **`--token-stdin` no longer loses silently to another credential source.** Combining it
  with `--token-pool` or `--token-keyring` used to ignore the piped token and authenticate
  with the pool or keyring entry. Both combinations are now rejected with `INVALID_INPUT`,
  like `--token-file` and `GOFILE_TOKEN` already were, and `gft login --export-token FILE`
  no longer prompts for a hidden token when `--token-pool` or `--token-keyring` is given.
- **Documentation and help text match the code.** `SafeTarExtractor` reports `INVALID_INPUT`
  for unsafe tar members; `gft-mcp --transport streamable-http` binds `127.0.0.1:8000/mcp`
  by default instead of requiring `--host`/`--port`/`--path`; the `~80 ms` QuickJS figure is
  script evaluation (first call `~210 ms` including the script download); `--upload-workers`
  exists only on `upload`; a parity pack has at most `128` data shards; `git-lfs --lfs-mode
  transfer` is documented as the second command that writes no envelope to `stdout`; and
  `--once`, `--max-cycles`, `--watch-interval`, and `git-lfs` help name every command that
  uses them; `lifecycle heal` is documented as re-uploading files that are missing or
  altered remotely (it does not inspect expiry); and every QuickJS figure names script
  evaluation (`~80 ms`) separately from the first call in a process (`~210 ms`).
- **Sizing figures are measured, and the file ceilings are labelled.** `docs/reference/limits.md`
  §13 reports the 2026-12-13 measurements (2 vCPU sandbox, loopback fixtures) in place of the
  earlier `289` → `468` files/s upload figure, which the bundled simulator no longer reproduces,
  and states that the `10,000,000`-file ceilings are validation limits: planning a durable
  upload holds about `2.1 KiB` per file in memory, so a job that large needs tens of gigabytes
  of RAM.
- **`gft serve --serve-requests N` answers the last request.** The bounded gateway run
  returned as soon as the Nth connection was accepted, and because `ThreadingHTTPServer`
  serves it in a daemon thread the process exited before the response was written, so the
  Nth client saw the connection close without a reply (reproduced on every run against live
  Gofile content). The bounded run now keeps handler threads joinable and waits for them in
  `server_close()`; a 30-second socket timeout keeps a client that connects without sending
  a request from holding the shutdown open.
- **`gft check` reports why it stopped when no target ran.** A run that failed before any
  download (for example `AUTH_REQUIRED` without an account token) returned `data: null`
  together with "inspect error code and per-target results". It now returns the specific
  reason; runs that produced per-target results keep the generic message.
- **The guides, READMEs, CLI reference, and `gft help public` state how `gft public` visibility
  works.** A file made public inside a private folder stays unreachable for anonymous readers
  until its parent folder is public too, and `upload --public` already publishes both. The
  2026-12-13 live probe also showed the converse: once the parent folder is public every child
  can be read and downloaded by another account, even a file that was never published or was
  made private again with `gft public FILE_ID --private`, so the documents now say that the
  parent folder decides access.

- **`gofile_tool.api.transport.API` is overridable again.** The transport split copied the base
  URL into `api/transport/client.py`, so assigning `gofile_tool.api.transport.API` (tests,
  loopback simulators) no longer redirected requests. `request` reads the package attribute.
- **The optional-extra analysis follows relative imports.**
  `tests/contract/tooling/test_optional_dependency_guards.py` ignored `from .part import ...`, so
  a package whose parts held the optional import looked dependency-free.
- **The PyPI overview quoted the wrong FastCDC bounds** (`1..16 MiB`, average `4 MiB`; the
  defaults are `64 KiB` / `256 KiB` / `1 MiB`), and test docstrings and release notes used audit
  labels (`U-06`, `N-10`, ...) that no document in the repository defines.
- `tests/unit/integrations/mcp/test_mcp_launcher_preflight.py` placed its `importorskip` guard after
  the import it was meant to guard, and three other modules imported the MCP server unguarded:
  without the `mcp` extra three of the four failed at collection and the fourth at run time.
- `docs/development/testing.md` showed an install command without the `zstd`, `http2`, and `keyring`
  extras that the suite exercises, and numbered two sections out of order.

## 0.2.3 beta thử nghiệm 5 — 2026-12-07

Repository layout release. Every `0.2.3 beta thử nghiệm 4` CLI script, JSON envelope (`schema_version: "1"`),
`GFTENC01`/`GFTENC02` file, `.gftpack.json` manifest, upload journal, and `gft-mcp` startup
configuration keeps working; no runtime module, flag, default, exit code, or file format changed.

### Changed

- **Tests are grouped by what they test.** `tests/unit/<package>/` mirrors `src/gofile_tool/`
  package by package (`96` modules), `tests/contract/` holds the `25` repository contracts
  (documentation, layout, release, security, tooling), `tests/regression/` the `13`
  cross-package suites, and `tests/security/` (`18`) and `tests/integration/` (`12`) stay flat.
  `tests/platform/` is gone: its Windows adapter module now sits with the `filesystem` and
  `cli/supervisor` modules it exercises.
- **Opaque test file names were replaced.** `42` files were renamed to the module and feature they
  cover: `36` from version stamps and wave labels (`test_v050_audit_*.py`, `test_v030_wave*.py`,
  `test_v023_*.py`, `test_wave*.py`, …) and `6` from generic names such as `test_regressions.py`.
- **The operations guide moved** from `docs/OPERATIONS_AND_QUEUE.md` to
  `docs/guides/operations-and-queue.md`.
- **The layout is a test.** `tests/contract/layout/` pins the exact membership of every group,
  the package chain, descriptive file names, the mirror of `tests/unit/` against the runtime
  package, the anchored `tools/` paths, and the absence of any pre-`0.2.3 beta thử nghiệm 5` path.

### Added

- `docs/development/layout-map.md`: the old → new table for every changed path (`131` rows).
  Test modules are internal, so there is no shim at an old path: a stale reference fails at
  import instead of silently testing something else.

## 0.2.3 beta thử nghiệm 4 — 2026-12-07

Cross-process hardening release for the control plane and the MCP HTTP launcher. Every
`0.2.3 beta thử nghiệm 3` CLI script, JSON envelope (`schema_version: "1"`), `GFTENC01`/`GFTENC02` file,
`.gftpack.json` manifest, upload journal, and `gft-mcp` startup configuration keeps working.

### Security

- **Every loopback MCP HTTP bind is protected against DNS rebinding.** `gft-mcp --transport
  streamable-http` passes an explicit `Host`/`Origin` allowlist for any address in
  `127.0.0.0/8`, not only the three loopback hosts the SDK protects by itself; a foreign
  `Host` is answered with `421` and a foreign `Origin` with `403`. A non-loopback bind keeps
  the SDK default and is warned about, because a reverse proxy legitimately rewrites `Host`.
- **A principal is never left behind when its audit record cannot be written.** If
  `controlplane-user-add` cannot append the `principal.create` record, the principal store is
  rolled back under the same lock, so the subject can be created again and no unusable
  token stays registered.

### Changed

- `gft-mcp --host` must be an IP literal or a hostname. A `host:port` form, a path, or an
  otherwise malformed value is rejected at startup (exit code 2) instead of failing silently
  inside the HTTP server.
- `gft-mcp --transport streamable-http` resolves the host and checks that the port can be
  bound before starting the server, and reports an unresolvable host or a port already in
  use as `Invalid MCP policy` (exit code 2) instead of exiting with a bare status code.
- Audit readers (`audit-verify`, `AuditLog.verify()`, `AuditLog.tail()`) ignore a final
  fragment that a concurrent writer has not finished, so verifying a log while other
  processes append no longer reports a spurious `SCHEMA_ERROR`. `AuditLog.append()` still
  refuses to extend a log it cannot fully parse.

### Fixed

- An audit record whose trailing newline was lost (a crash between the record body and the
  newline) no longer makes the next append write two records on one line; the fragment is
  terminated first.
- Reading or appending to an audit log that cannot be opened is reported as
  `FILESYSTEM_ERROR` instead of a raw `OSError`.

### Added

- `tests/unit/test_v050_audit_n13_followups.py`: real multi-process tests (four writers and a
  concurrent reader keep one hash chain; concurrent `add_principal` calls create a subject
  once and never lose a distinct subject), plus launcher preflight and rebinding tests. The
  end-to-end HTTP test now asserts the `421`/`403` answers.

## 0.2.3 beta thử nghiệm 3 — 2026-12-07

Follow-up hardening release for the fail-safe items left by the second review round and the remaining audit
recommendations. Every `0.2.3 beta thử nghiệm 2` CLI script, JSON envelope (`schema_version: "1"`),
`GFTENC01`/`GFTENC02` file, `.gftpack.json` manifest, upload journal, and `gft-mcp` startup
configuration keeps working. Two behaviour changes are listed under **Changed**.

### Security

- **Control-plane principals are durable and writers are serialized across processes.** Token
  hashes are stored in a `0600` JSON store next to the audit log
  (`<audit>.principals.json`), replaced atomically and rejected when it is a symlink, so a
  token issued by one process authenticates in the next one and a subject cannot be created
  twice. Audit appends take a cross-process lock, re-read the chain head, and fsync every
  record, so concurrent writers extend one hash chain instead of forking it.
- **MCP clients are closed deterministically.** Every tool call and resource read closes its
  `Gofile` client when the operation ends instead of leaving pooled sockets to the garbage
  collector; a failing `close` never masks the operation's result.
- **`gofile_repo_snapshots` can list encrypted repositories.** The new optional `key_env`
  argument names an environment variable of the server process that holds the passphrase.
  The secret never crosses the MCP protocol, the name must be an environment-variable name,
  and an encrypted repository without a key still fails closed with `AUTH_REQUIRED`.
- **`gft-mcp --transport streamable-http` binds an explicit policy.** `--host`, `--port`, and
  `--path` replace the SDK defaults (`127.0.0.1:8000/mcp`); a non-loopback bind prints a
  warning.
- **The local hash cache rejects a symlinked database path** (`UNSAFE_PATH`) and reports
  SQLite driver failures as `FILESYSTEM_ERROR` instead of tracebacks.
- **Stored `last_error` values are bounded and URL-scrubbed.** The scheduler and `gft watch`
  record the exception type, the `GofileError` code, and a summary in which URLs are reduced
  to scheme and host, so capability links and presigned query strings are not kept in results.

### Changed

- `gft-mcp --host`, `--port`, and `--path` require `--transport streamable-http`; passing
  them with the default `stdio` transport is rejected (exit code 2) instead of ignored.
- A file that vanishes between planning and hashing no longer fails a whole `sync` with
  `UNSAFE_PATH` on either hash path: it is skipped and listed in `vanished`, and with
  `--mirror` its remote object is kept until the next run.
- `LocalHashCache.hash_tree()` statistics gained `vanished` and `pruned`, and rows for paths
  that no longer exist are deleted after every run unless `prune=False` is passed.
- `BandwidthLimiter.consume()` counts and reports bytes only after the pacing wait completes;
  a cancelled or expired wait no longer leaves progress claiming bytes the caller discards.

### Fixed

- Job journals reject state that cannot be serialized or is malformed
  (`INVALID_INPUT`/`SCHEMA_ERROR`) and report SQLite failures as `FILESYSTEM_ERROR`.
- `job_status` and the MCP journal summary work for job directories whose names contain `?`,
  `#`, `%`, or spaces.
- `gft watch` treats a new or removed directory as a change, so an added empty directory is
  mirrored.

### Added

- `tests/unit/test_v050_audit_n12_followups.py` (24 tests) and an end-to-end `streamable-http`
  launcher test that binds the requested host, port, and path.
- The release workflow installs `git-lfs` (pinned by SHA-256) so the real `git lfs`
  integration tests run on CI instead of skipping.
- `skills/gofile-tool/` is byte-identical to the bundled `src/gofile_tool/skill/`.
## 0.2.3 beta thử nghiệm 2 — 2026-12-07

Security hardening and audit-fix release. Every `0.2.3 beta thử nghiệm 1` CLI script, JSON envelope
(`schema_version: "1"`), `GFTENC01`/`GFTENC02` file, `.gftpack.json` manifest, upload journal,
and `gft-mcp` startup configuration keeps working. Two behaviour changes are listed under
**Changed**: encrypted repositories now need their key for `snapshots`/`check`, and options a
command does not use are rejected instead of ignored.

### Security

- **Encrypted repository metadata is no longer readable without the key.** Snapshot documents of
  encrypted repositories are stored as `GFTENC` ciphertext (file names, tags, sizes, timestamps,
  and chunk references), and `gft repo --repo-action snapshots|check` — with or without
  `--prune` — fails closed with `AUTH_REQUIRED` (exit code 3) unless `--key-env` supplies the
  passphrase. Plaintext repositories are unchanged; legacy plaintext snapshot documents inside an
  encrypted repository stay readable when the key is supplied.
- `GFTENC02` passphrase streams authenticate the whole header, including `eph_pub`; flipped bits
  at header offsets 40/68 now raise `INTEGRITY_ERROR` without leaving a partial file.
- The S3 gateway recomputes SigV4 signatures with the configured secret and compares them in
  constant time; forged, zeroed, and key-prefix signatures get `403`.
- MCP resources are read through the same scope policy and concurrency semaphore as tools, and
  `gft-mcp` refuses to start when a scope does not cover every enabled tool.
- The WebUI takes its token from a URL fragment or `X-GFT-Token` header, rejects weak tokens and
  wildcard binds, and sends a strict CSP with `Referrer-Policy`.
- `gft sign -o FILE` no longer overwrites an existing file (`COLLISION` unless `--force`).
- Webhooks accept only `https` or loopback `http` URLs without credentials, retry only
  `429`/`5xx`/connection failures, and never follow redirects, so a signed body is not replayed
  to another host.
- Storage plugin downloads are atomic and refuse symlink destinations (`UNSAFE_PATH`).

### Changed

- `gft repo --repo-action snapshots|check` on an **encrypted** repository requires `--key-env`
  (`AUTH_REQUIRED`, exit code 3). The MCP tool `gofile_repo_snapshots` has no key parameter and
  therefore only works with plaintext repositories.
- **Options a command does not use are rejected** with `INVALID_INPUT` (exit code 2) and the
  message `Option(s) not used by 'gft <cmd>': <flags>. Run 'gft help <cmd>' for its options.`;
  `gft help <cmd>` lists the accepted options.
- `sync` push deletes the remote object it replaced once every upload succeeds (also without
  `--mirror`), and `sync --pull` downloads the newest object when several share a name, with a
  warning. Destinations that collide only by case, file-vs-directory, or temporary-file suffix
  are rejected before any download with `COLLISION`.
- Unknown storage plugin options are rejected with `INVALID_INPUT`, and backup jobs can no longer
  inject transport objects (`client`, `session`, `sftp_client`).
- `gft serve` gateways stream GET responses in `4 MiB` windows instead of buffering whole objects
  (peak RSS of a 64 MiB GET fell from about 199 MB to about 28 MB).
- The default `--auth-mode` is `auto` (was `browser`); `--auth-mode browser` still needs host
  Chromium libraries.
- `gft public ID --private` (SDK: `set_public(..., public=False)`) makes content private again.
- `-V` / `--version` was added, and the WebUI port is validated (`INVALID_INPUT` outside
  `0..65535`).

### Fixed

Transfers, sync, pack, and archive:

- One unsafe remote name no longer aborts a whole directory: it is skipped with a warning (at
  most 20; `--strict` keeps the fail-fast behaviour).
- Uploads retry `429`, `5xx`, and connection timeouts within `--retries`; ambiguous failures are
  not replayed. Guest creation can be retried with `--retry-guest`.
- Stream read timeouts map to `NETWORK_ERROR` instead of `FILESYSTEM_ERROR`; store `401`/`403`
  map to `ACCESS_DENIED` and `404`/`410` to `NOT_FOUND` instead of being retried as transport
  errors.
- Pack store failures separate transport errors from integrity errors, and `archive-extract`
  retries its byte ranges.
- `pack-upload` raises `chunk_size` automatically when a parity pack would otherwise need more
  than 128 data parts; `pack-inspect` counts intact data **and** parity shards (`healable`,
  `parity_present`, `intact_shards`, `missing_parity`); the `pack-download` fallback path heals
  missing or corrupt data parts from parity; malformed `.gftpack.json` manifests are rejected
  with `SCHEMA_ERROR`.
- `archive-download` on a file that is not a tar reports `INTEGRITY_ERROR` with a clear message
  instead of leaking `tarfile.ReadError`, and `archive-extract` reports `INVALID_INPUT` when a
  folder holds more than one `.gftidx.json` index.
- AIMD pacing also gates transfer workers, and the Git LFS agent pages through remote listings
  (up to 10,000 pages).

Gateways:

- `gft serve --protocol http` answers `502`/`503` with `Retry-After: 5` instead of hanging when
  the store returns `429`.
- WebDAV and S3 answer `400 Bad Request`/`InvalidArgument` for `%2e%2e`, `%00`, reserved names,
  and `:` (the HTTP gateway answers `404`) instead of dropping the connection; chunked `PUT`
  without a length gets `411 Length Required` and stores no empty object; S3
  `CompleteMultipartUpload` validates part order and ETags; uploads stream through a temporary
  file instead of being buffered in memory.

MCP:

- Cancelled downloads remove their `.part` and `.part.json` files.
- `gft-mcp` validates options and scopes at startup and enforces a 1024-byte floor for
  `--max-result-bytes`.
- Files above the download ceiling fail with `INVALID_INPUT` instead of returning
  `ok: true, completed: 0`.
- `create_server` rejects non-finite or non-positive policy values, and `gofile_info` tolerates
  malformed metadata.

Jobs, storage plugins, and operations:

- Backup archives are named `<stem>-YYYYMMDDTHHMMSSZ[-N]<ext>`, the restore drill picks the
  newest archive, and pruning works per group; unsafe job names are rejected before any remote
  walk.
- Storage plugin `list()` returns full keys recursively, plugin errors map to the right codes
  (S3, WebDAV, SFTP), plugins are closed after every backup and restore drill, and retention
  pruning only deletes archive-shaped keys.
- `gft watch` survives transient network and filesystem errors, the scheduler computes the next
  run from the completion time, and the SQLite journal and `reconcile` guard against corrupt
  state and back the journal up with `Connection.backup()` (WAL-aware).
- The TUI validates remote sizes and `max_items`, lists symlinks without following them, and
  survives entries that disappear or malformed `children`.
- `AsyncGofile` retries only `GET` requests and honours the synchronous client's retry policy.
- Control-plane audit records that are valid JSON but malformed raise `SCHEMA_ERROR`, audit
  details must be JSON-serializable, quota counters tolerate broken values, relative diagnostic
  export names land in the output directory, and the plugin registry is lock-guarded.
- `audit-verify` exits `5` (`INTEGRITY_ERROR`) when the hash chain is broken.

Packaging and documentation:

- The stale `PKG-INFO` is no longer shipped in the source distribution.
- Help text only advertises options a command accepts; `gft help check`, `queue run --jobs`,
  `archive-extract`, and `keygen -o` describe the real contract; the live smoke harnesses accept
  folder targets and report Premium-gated `move` as `premium_required`.

### Added

- Integration tests that drive the `gft git-lfs` custom transfer agent with the real `git lfs`
  binary (`git lfs push`, `git lfs pull` in a fresh clone, and the missing-object failure path).
  They need no network or Gofile account, skip unless `git-lfs` is on `PATH`, and can be forced
  with `GFT_TEST_GIT_LFS=/path/to/git-lfs`.
- `client.repo_snapshots(..., passphrase=...)` and `client.repo_check(..., passphrase=...)`
  keyword arguments for encrypted repositories.

## 0.2.3 beta thử nghiệm 1 — 2026-12-02

### Added

- **FastCDC Deduplicated Backup Repository (`gft repo` / `rp`)**: content-defined Gear
  rolling-hash chunking (`min 64 KiB / avg 256 KiB / max 1 MiB`) with content-addressed
  chunk storage, encrypted/signed snapshots (`init`, `backup`, `snapshots`, `restore`,
  `check --prune --yes`), and zero-reupload cross-snapshot deduplication.
- **Zero-Staging Direct Unpack & GF(2^8) Reed-Solomon Erasure Coding (`pack-upload` /
  `pack-download` / `pack-inspect`)**: `--parity-shards 0..64` Vandermonde Reed-Solomon
  parity generation and automatic recovery of missing/corrupted remote parts, binary
  SHA-256 Merkle root verification, `--direct-unpack` parallel `os.pwrite` reassembly
  requiring `0 bytes` temporary `.part` staging disk, and `gft pack-inspect` (`pi`).
- **Chunk-Bitmap Resumable Segmented Downloads (`--resume-segments`)**: persists
  cryptographically verified per-segment SHA-256 checkpoints in `.part.gftseg` so
  interrupted multi-segment HTTP `Range` downloads resume only missing byte ranges.
- **`GFTENC02` Cryptographic Envelope, Keypair Management & Ed25519 Manifest Signing**:
  `--kdf argon2id` memory-hard passphrase derivation, `X25519` public-key recipient
  encryption (`--recipient-pubkey` / `--identity-key-env`), `O(1)` random-access AEAD
  frame decryption (`decrypt_range`), deterministic `AES-GCM-SIV` filename encryption
  (`--encrypt-filenames`), and `gft keygen` (`kg`), `gft sign`, and `gft verify-sig`.
- **Zstandard (`.tar.zst`) & `.gftidx` Single-Member Extraction**:
  `--archive-compression gzip|zstd|none` and `gft archive-extract` (`ae`) extracting a
  single file from a remote indexed archive via HTTP `206` byte-range read without
  downloading the entire bundle. The CLI publishes the `.gftidx.json` index for
  `--archive-compression none` without encryption; a seekable multi-frame `.tar.zst`
  with an index is built by the SDK (`archive_upload(..., compression="zst",
  with_index=True)`).
- **Local Protocol Gateways (`gft serve` / `sv`)**: built-in `HTTP 206 Range` media
  streamer (with transparent `gftpack` & `GFTENC` random-access byte translation),
  `WebDAV` server (`PROPFIND`/`GET`/`HEAD`/`PUT`/`DELETE`/`MKCOL` for OS Finder/Explorer
  & `rclone`), and `S3`-compatible XML gateway (`ListBuckets`, `ListObjectsV2`,
  `GetObject` Range, `HeadObject`, `PutObject`, `DeleteObject`).
- **`AsyncGofile` HTTP/2 SDK Client, AIMD Congestion Control & OS Keyring**:
  `from gofile_tool import AsyncGofile` multiplexing concurrent API calls via optional
  `gofile-tool[http2]` (`httpx[http2]`), `--adaptive-rate` (`AIMDController`), and
  `--token-keyring SPEC` (`gofile-tool[keyring]`).
- **Concurrent Remote Tree Indexing, SQLite Local Hash Cache, Git LFS, Lifecycle, Watch,
  Signed Webhooks, Dual-Pane Rich TUI & MCP v2**: 16-worker concurrent BFS remote walk
  + `--hash-cache FILE` `(dev, inode, size, mtime_ns)` SQLite cache, `gft git-lfs`
  standalone custom transfer agent, `gft lifecycle` (`audit|keepalive|heal`), `gft watch`
  (`wt`), HMAC-SHA256 `--webhook-url`, `gft tui` (`--once` & interactive browser), and
  `gft-mcp` v2 (`--allow-pack`, `--allow-repo`, `--allow-resources` `gofile://content/{code}`,
  and `--transport stdio|streamable-http`).

## 0.2.3 — 2026-12-02

### Added

- Lightweight ~80 ms embedded QuickJS website-token provider (`--auth-mode quickjs` and
  `--auth-mode auto` via `gofile-tool[quickjs]`) removing the mandatory 300 MB Chromium
  browser requirement while isolating `wt.obf.js` (`8 MiB` script ceiling) inside a
  `64 MiB` RAM, zero-IO sandbox.
- Persistent HTTP/1.1 connection pooling (`HTTPAdapter(pool_connections=64, pool_maxsize=1024)`),
  `1 MiB` streaming upload read buffers (`16x` fewer syscalls vs `64 KiB`), multi-segment
  parallel HTTP `Range` downloads (`--segments 1..128`, `1 MiB` min segment, `os.pwrite`),
  and hardware-maxed concurrency (`--workers 1..1024`, `--upload-workers 1..256`,
  `--retries 0..100`, `check` `1..256` jobs and `4096` combined workers, parallel
  `queue drain --jobs 1..128`, multi-core local SHA-256/MD5 pre-hashing).
- Ten-million-file scale architecture: `SQLiteJournal` (`--journal-backend sqlite`, O(1)
  WAL checkpoints), `512 MiB` JSON journal cap, `10,000,000` file/entry limits across
  `plan_upload`, `upload_tree`, `select_files`, `1,000,000` `walk`/`sync`/`reconcile`
  pages, `1,000,000` batch/queue entries (`8192`-char lines, `batch -` stdin),
  `info --max-depth 1..1024`, `16 MiB` CLI profile cap, and `1000x100000` terminal tables.
- Multi-account `--token-pool FILE` (`TokenPool`) with automatic thread-safe token
  rotation on HTTP `429 RATE_LIMIT` and aggregated multi-account `gft quota --token-pool`.
- Single-stream directory bundling (`gft archive-upload` / `au` and `gft archive-download`
  / `ad`) with deterministic `.tar.gz`, optional `GFTENC01` AES-256-GCM `--key-env`, and
  `SafeTarExtractor` blocking path traversal, symlinks, hardlinks, FIFOs, and setuid bits.
- Zero-disk UNIX pipe streaming (`gft stream-upload` / `su` from `stdin` and
  `gft stream-download` / `sd` to `stdout`) with in-flight SHA-256 + MD5 verification.
- Zero-temp-disk chunked split/reassemble (`gft pack-upload` / `pu` via `_SliceStream`
  across `1..256` workers and `gft pack-download` / `pd`), client-side streaming
  encryption (`gft encrypt` / `gft decrypt` `GFTENC01`), and incremental `gft sync`
  supporting push, `--pull`, `--mirror --yes` (orphan pruning), and `--bidirectional`
  two-way non-destructive merge.
- Content-addressed remote deduplication (`gft dedup` / `dd` with `--recursive`,
  `--same-name`, and `--apply --yes`), zero-bandwidth server-side cloud clone
  (`gft clone` / `cl` resolving share URLs/codes or UUIDs into owned folders),
  and bundled official Agent Skill (`gft skill` / `sk` `show|path|check|install`
  plus `skills/gofile-tool/` and helper scripts).
- Crash-recovery journal reconciliation (`gft job-reconcile --job-dir ... --apply` and
  `gft upload --recursive --resume --reconcile`), `gft quota` (30-day sliding `ipTraffic`
  + storage summary), `gft clean-locks` + zero-litter POSIX `/tmp/gft-locks-{uid}` locks,
  `--upload-region fastest` latency prober, Python SDK v2 (`with Gofile(...) as client:`,
  `TokenPool`, `progress_callback`, `dedup()`, `clone()`, `archive_upload()`,
  `archive_download()`, `stream_upload()`, `stream_download()`, `sync_bidirectional()`,
  `sync_push(mirror=...)`, `pack_upload()`, `quota()`), expanded `gft-mcp` (`8` tools
  including `gofile_tree`, `gofile_quota`, `gofile_dedup`, `gofile_upload`, `10,000,000`
  scan/plan bounds, `1024` depth/workers), and updated Vietnamese (`--lang vi`) catalog.

### Fixed

- Routed binary stdin/stdout streaming commands (`stream-upload`, `stream-download`,
  `batch -`) in-process under `termination_guard()` so child worker JSON IPC never
  interferes with raw pipes; fixed `sync --mirror --yes` batch deletion signature.
- Preserved informative API status strings in `decode_response` while keeping safe
  allowlist redaction, pruned filtered-empty directories in `plan_upload --include`,
  fixed `verify` `matched` tri-state (`null` when `--sha256` is omitted), accepted
  iterables in `client.delete(...)`, bounded MCP queue directory scans with early stop,
  and eliminated `.gft-lock-*` directory litter.

## 0.2.2 — 2026-11-09

### Added

- Disposable download verification with `gft check` / `gft ck`: offline preview,
  explicit execution, shared payload budget/rate, bounded parallel targets and files,
  per-target cleanup, overlap locks, selection/order controls, fail-fast and private
  create-only JSON reports. The standalone `gft-check-downloads` remains available.
- Reusable CLI profiles with `-p` / `--config`, explicit option overrides, and
  `profile init/list/show/validate/path/resolve`. `pf`, `config` and `profiles` are
  aliases. Profiles store configuration references, not credentials or execution consent.
- Offline `commands` and `examples` discovery, grouped help and shell completion.
- Terminal themes, configurable width/row limits and compact headers; readable byte,
  rate and duration units; `d`/`u` aliases and short timeout/retry/dry-run flags.
- Offline `doctor --local`, private diagnostic exports, and credential-free fixed-host
  connectivity checks with `doctor --network-only` / `--network-strict`.
- Persistent download queue with staged enqueue, account binding, per-job locks,
  explicit resume and cooperative cancellation. MCP job status can inspect queue roots.
- `guest` and hidden-prompt `login` commands with private token export/reuse.
- Metadata pagination, sorting, filtering and depth controls for `info`; fixed upload
  regions and creation-time bounds for search.
- PEP 561 typing marker, parser-generated CLI reference, bilingual workflows and a
  standalone PyPI description. Developer tooling includes local streaming benchmarks,
  artifact validation, reproducible-build comparison and scoped runtime SBOM generation.

### Changed

- **CLI migration:** raw `--token` arguments are removed. Use `--token-file`,
  `GOFILE_TOKEN`, or the supervised CLI's `--token-stdin` instead.
- **MCP dependency migration:** optional MCP SDK changes from 1.30 to `>=2.3,<2.4`.
  Python integrations using SDK objects must migrate `FastMCP`/camelCase fields to
  `MCPServer`/snake_case. Existing tool names and the stdio executable remain unchanged.
- Default supervised upload/download/batch deadline increases from 300 to 7200 seconds;
  explicit deadlines still override it. Disposable checks use cooperative deadlines.
- Account lookup uses the documented `/accounts/getid` and `/accounts/{id}` routes.
  Copy/import/search accept password environment references. All CLI expiry changes
  require `--yes`, including clearing expiry.
- **Error-contract migration:** HTTP 401/403 `error-notPremium` maps to `ACCESS_DENIED`;
  an unambiguous tier response uses `PREMIUM_REQUIRED`. HTTP-200 `error-notOwner`
  maps to `ACCESS_DENIED`/exit 3 rather than `API_ERROR`/exit 6. Unknown provider
  `api_status` values are now null rather than reflected verbatim.
- Profile output defaults to auto: Rich on terminals and JSON when redirected.
  Pin `--json` in scripts. Rich tables default to 50 rows; JSON remains complete.
- Rich compatibility includes 15.x. CI actions use pinned Node 24 releases;
  self-hosted runners require version 2.327.1 or later.

### Fixed

- Return safe versioned JSON for profile/catalog parse errors instead of raw argparse
  stderr. Centralize frontend aliases and deduplicate shell-completion flags.
- Share fail-fast developer quality tasks with CI; include lint/type/security tools
  in the dev extra and separate release tooling in the release extra.

- Preserve Python 3.9 runtime compatibility and lazy help/version imports.
- Align disposable-check failures with the bundled v1 JSON error schema.
- Correct CLI language handling, plain-output warnings, `NO_COLOR` handling, batch
  link-refresh forwarding and read-only job-status inspection.
- Validate download ranges, file identities, sizes, checksums, pagination and selection
  bounds before accepting data; reject contradictory or malformed metadata.
- Harden partial-download recovery, path collision checks and recursive-upload resume
  preflight. Honor cancellation and deadlines during local checksum verification.
- Preserve primary failures and descriptor ownership during storage/journal cleanup;
  enforce read/exclusive/append mode semantics and portable filename restrictions.
- Preserve explicit zero deadlines and reject invalid numeric settings without leaking
  Python exceptions. Validate integer versions and account fingerprints in local state.

### Security

- Do not replay guest-account creation or mutations after uncertain completion.
- Preserve existing token exports on initialization failure; reject symlink exports
  when overwriting. Redact direct-link auth arrays and known credential fields.
- Restrict reflected API statuses and browser-signature values; return fixed error
  messages for proxy/TLS/timeout failures rather than credential-bearing exceptions.
- Keep subprocess execution shell-free and provide an opt-in restricted Chromium
  seccomp profile. Forced process termination can still leave files or remote changes.

### Limitations

- Download verification is not a retention-renewal receipt. Payload budgets are not
  exact on-wire limits, and forced termination can leave temporary payloads.
- Native-platform, container, live-provider and signing validation are tracked separately
  from the offline suite; see [verification scope](docs/development/verification.md).

## 0.2.1 — 2026-11-05

Stabilization release for 0.2.0: defect fixes, message localization and a
documentation pass. CLI contract changes are additive (`--force`, `--lang`).

### Fixed

- CLI errors report their real cause instead of a generic message: missing paths,
  permission denied, directories passed where a file is expected and other
  filesystem failures are labeled precisely (mapped to `FILESYSTEM_ERROR`, exit 6).
- `--export-token` is create-only; running again with an existing file now fails
  with `COLLISION` and an actionable message instead of `INVALID_INPUT`.
- `--value-file` with invalid JSON names the offending file; `--value` and
  `--value-file` together are rejected instead of one silently winning.
- Batch list lines of exactly 2048 characters are accepted (newline off-by-one).
- `upload --recursive` without `--folder-id` and malformed folder-creation
  responses report dedicated errors instead of a misleading input error.
- MCP job summaries of a missing journal return `NOT_FOUND` instead of `UNSAFE_PATH`.
- MCP configured roots containing `..` segments are normalized instead of being
  rejected as outside the root.
- Transport error messages distinguish an unrecognized JSON `status` field from a
  non-JSON response body.
- Guest account minting (`POST /accounts`) is retried on transient failures like
  GET requests; content mutations are still never replayed.
- `error-notPremium` responses explain that they are a server-side account-tier
  gate, not a local configuration problem.
- `gft doctor` reports an unavailable website-token provider as a diagnostic
  instead of failing the command.
- The CLI watchdog no longer swallows worker stderr: a bounded tail is attached
  to `warnings` on failure and on hard deadlines.
- Non-dict worker results are rejected as `WORKER_ERROR` instead of crashing the
  supervisor.
- `gft mcp` prints a redirect hint to `gft-mcp` instead of an empty error.

### Added

- `--lang {en,vi}` / `GFT_LANG`: error and warning messages in Vietnamese or
  English (`gofile_tool.i18n`, SDK `i18n.set_language()`). Default `en`; error
  codes, exit codes and data fields are never translated.
- `--force`: allow `--export-token` to overwrite an existing credential file
  (mode 0600 kept). Default remains create-only; rejected for recursive uploads.
- `upload --dry-run` emits a warning when it skips `--export-token` handling.

### Changed

- Documentation revised across the board: README, English README, CLI reference,
  automation contract (non-empty `warnings` semantics), architecture, testing and
  migration notes.
- Slimmer source distribution: research/benchmark trees and internal release
  notes are no longer shipped.

### Validation

- 408 tests, 100% statement and branch coverage, ruff lint and format clean.
- Clean-venv smoke against the live service: doctor, info, download, links, guest
  upload with `--export-token`, collision handling, `--force` and delete.

## 0.2.0 — 2026-11-04

First stable release of the CLI, Python SDK and optional MCP stdio server.

- Native Windows/macOS, Docker execution and long endurance runs are not verified
  in this release; the stable version label does not close those gaps.

## 0.2.0 prereleases — 2026-11-04 (rc1 … rc4.dev2)

Development milestones leading to 0.2.0:

- Durable recursive upload jobs: source preflight, atomic journals, verified
  resume and explicit `inflight` markers that block automatic replay.
- Local upload planning (`upload --dry-run`), offline and network-free.
- Management commands: account/servers, mkdir, rename, set, copy, move, import,
  search, public, delete, direct-link/update-link/delete-link, restore,
  empty-recycle — with credential redaction and `--yes` for destructive actions.
- `tree`, `links`, `batch`, `verify` (SHA-256) and `schema` commands; include/
  exclude globs and size/file-count filters.
- Rich terminal output with automatic JSON on pipes; versioned JSON envelope and
  exit-code contract; Bash/Zsh/Fish completion.
- Shared per-client bandwidth limit, cooperative cancellation, hard-deadline
  supervisor and identity-checked download link refresh.
- Security hardening: Chromium sandbox on by default, anchored no-follow file
  I/O, collision-safe publication, destination locks, structured
  password/expiry/frozen errors.
- 100% statement/branch coverage policy with fault-injection tests; CI matrix
  defined for Ubuntu/Windows/macOS × Python 3.9–3.14.

## 0.1.0

Initial MIT-licensed release. Original notices are retained in
LICENSES/MIT-original.txt; this distribution is Apache-2.0.
