---
name: Bug report
about: Reproducible GFT issue (redact credentials)
---
## Environment
- OS / Python / `gft --version`:
- Installation method:

## Reproduction
Command (replace token/password/proxy credentials with REDACTED):

## Expected / actual
Exit code and sanitized JSON:

## Diagnostics
`gft doctor --json` (review before sharing). Never attach owner tokens,
credential files, private content, or complete proxy URLs containing passwords.

## Safe offline evidence

Prefer `gft doctor --local --json` and review the result before sharing. Record source commit (if installed from source), exact version, Python, platform, install extras and whether the problem occurs in a clean environment.

## Transfer / persistent state

- Interface: gft / Python SDK / queue module / MCP host:
- Sanitized error.code and process exit code:
- New run or explicit resume; final state (not raw journal):
- Filesystem type and permissions, free space (no private paths):
- Does a writer still hold the job lock?
- Remote mutation might already have succeeded: yes / no / unknown:

Do not attach raw token files, account fingerprints, journals, private content IDs/direct links or full environment dumps. Do not rerun destructive operations merely to improve a bug report.
