"""Prevent local audit evidence and credential files entering Docker build context."""

from pathlib import Path


def test_docker_context_excludes_local_audit_and_credential_files():
    root = Path(__file__).resolve().parents[3]
    patterns = {
        line.strip()
        for line in (root / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert {
        "_audit",
        ".mypy_cache",
        ".ruff_cache",
        "AUDIT_REPORT.md",
        "DELTA_REPORT.md",
        "EXECUTION_LOG.md",
        "**/.netrc",
        "**/.git-credentials",
        "**/.env.*",
    } <= patterns
