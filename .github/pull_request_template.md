## Summary

Describe the problem, the chosen approach and any intentionally excluded scope.

## Validation

List commands, interpreter/OS and results. Distinguish local fixtures from live-service tests; identify skipped checks.

## Compatibility

Describe CLI/SDK/schema changes, migration requirements and documentation updates.

## Review checklist

- [ ] Regression tests cover the change and relevant failure paths.
- [ ] Lint, formatting and tests pass for the affected components.
- [ ] User-facing changes are documented in the README/reference and changelog.
- [ ] No credential, private content or unrelated data is included.
- [ ] Copyright, license and third-party notices are preserved.

## Evidence scope

- Source commit and dependency lock:
- Offline fixtures versus authorized live targets:
- Native operating systems actually run; skips and reasons:
- Archive/wheel verification and artifact hashes:
- Changes to permissions, deadlines, retries, journal schemas or mutation uncertainty:

## Extended gates

- [ ] Strict runtime/tools types and relevant security rejection paths checked.
- [ ] Runtime statement/branch coverage gate maintained without new exclusions.
- [ ] README VI/EN and generated PyPI description are synchronized.
- [ ] CLI options, SDK errors, MCP startup grants and migration notes match implementation.
- [ ] Documentation checker passed; external/live claims have separate evidence.
- [ ] No automatic publish/signing/remote mutation was introduced without approval.
