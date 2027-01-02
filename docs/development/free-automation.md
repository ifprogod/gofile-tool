# Free automation: what reviews this repository, and what is one click away

Every check on this page is free. The distinction that matters is not price but *who owns the
trigger*: a workflow in this repository runs because the repository says so, while a GitHub App runs
because an owner installed it once, from a page a workflow cannot reach. This page keeps both kinds
in one list, so the second kind is a decision rather than a rumour.

## 1. Scans and reviews that run from this repository

| Workflow | Trigger | What it proves | Cost |
|---|---|---|---|
| `ci.yml` | every push, every pull request | tests and the quality gates in `docs/development/workflow` | Free on a public repository |
| `dependency-review.yml` | pull request with a manifest change | a diff that adds a `high` or `critical` advisory fails the pull request | Free, no secret |
| `workflow-audit.yml` | workflow or `dependabot.yml` change, weekly, manual | `zizmor` audits the workflow files and the Dependabot configuration, then uploads findings to the Security tab | Free, no secret |
| `image-scan.yml` | `Dockerfile`, `pyproject.toml`, weekly, manual | `trivy` finds fixable `HIGH` and `CRITICAL` packages inside the image the release publishes | Free, no secret |
| `scorecard.yml` | weekly, on `main`, on a branch-protection change | the OpenSSF Scorecard grade for branch protection, pinned dependencies, token permissions and signed releases | Free, no secret |
| `docker-validation.yml` | pull request, `main` | the image builds and runs read-only with no network | Free |
| `check-links.yml` | weekly, manual | the deployed documentation site has no dead link | Free |
| `pr-agent.yml` | pull request opened or reopened, `/review` command | an LLM review on a free route, with a five-route fallback chain | Free, needs a free OpenRouter key |

CodeQL, Dependabot and Socket Security also run, but GitHub owns their triggers: CodeQL and Dependabot
are configured outside the workflow directory, and Socket Security is an installed app. They are
listed in `docs/development/verification` instead, because this page only claims what a reader can
change by editing a file here.

## 2. What the scans already found

The first local `zizmor` run is the reason `workflow-audit.yml` exists: it found eleven things in
workflows written by hand — ten checkouts that left `GITHUB_TOKEN` in `.git/config` where an uploaded
artifact could pick it up, all fixed with `persist-credentials: false`, and one `issue_comment`
trigger in `pr-agent.yml` that is deliberate, guarded and now carries the justification next to the
trigger so the next reader sees the reasoning instead of re-litigating it.

## 3. GitHub Apps that need one click, not a pull request

A workflow cannot install an app. These are the free options that review pull requests, and each one
needs an owner to open the link once. Whether a given tier is still free is their decision to make on
their own pricing page, so the condition is named rather than assumed.

| App | What it adds | Where the install starts |
|---|---|---|
| CodeRabbit | line-by-line review comments on each pull request | `https://coderabbit.ai` |
| Codex connector | a second reviewer summary with unresolved findings | the GitHub Marketplace listing for the Codex app |
| Socket Security | dependency review focused on supply-chain risk | `https://socket.dev` |
| Codacy | static analysis and coverage trends | `https://www.codacy.com` |
| DeepSource | static analysis with an autofix bot | `https://deepsource.com` |
| Sourcery | review comments for Python specifically | `https://sourcery.ai` |

Two of them are already active here: their comments appear on this repository's pull requests, which
is the evidence that the app is installed and not merely suggested. The rest are a decision for the
owner of the repository.

## 4. What is deliberately not added

- **Another AI reviewer that rewrites pull-request descriptions or posts a summary on every push.**
  The cost of a review bot is not minutes, it is reader attention: three bots saying the same thing
  trains people to skip all three. `pr-agent.yml` reviews once per pull request and `/review` asks
  for another round.
- **A secret scanner beside the native one.** GitHub's secret scanning and push protection are free
  and on for a public repository; a second scanner would mostly re-report the same strings.
- **A second SAST engine beside CodeQL.** CodeQL already runs on `main` and on pull requests; a second
  engine with a different database is a maintenance commitment, not a free win.
- **Anything that needs a paid key** — the free route is the constraint the reviewer is built around,
  and `docs/development/free-automation` is the page to update first if that changes.

## 5. Adding one more

Four rules, all enforced by tests rather than review:

1. the first line is `name:`, followed by a comment header that contains a `# Trigger:` line;
2. every `uses:` is pinned to a full 40-character commit, never a tag;
3. the workflow is named in `docs/development/workspace` in both languages, or
   `tests/contract/tooling/test_docs_inventory.py` fails;
4. `actions/checkout` sets `persist-credentials: false` unless the job pushes with git credentials,
   which no job here does.
