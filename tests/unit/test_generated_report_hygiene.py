"""Audit and benchmark output is not release source."""

from pathlib import Path


def test_generated_reports_are_ignored():
    root = Path(__file__).resolve().parents[2]
    assert "reports/" in (root / ".gitignore").read_text().splitlines()
