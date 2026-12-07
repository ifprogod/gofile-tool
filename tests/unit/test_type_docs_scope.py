"""Contributor instructions must reflect the full strict runtime CI gate."""

from pathlib import Path


def test_testing_document_describes_full_package_type_gate():
    root = Path(__file__).resolve().parents[2]
    workflow = (root / ".github/workflows/tests.yml").read_text()
    guide = (root / "docs/development/testing.md").read_text()
    from tools.dev import commands

    assert "python tools/dev.py types" in workflow
    assert ("-m", "mypy", "--strict", "src/gofile_tool") in commands("types")
    assert "mypy --strict src/gofile_tool" in guide
    assert "A full package strict pass still needs" not in guide
