"""Regression contract for the declared CPython support range and optional MCP SDK."""

from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[3]


def test_project_supports_python_311_through_314_and_mcp_sdk_24() -> None:
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = metadata["project"]
    assert project["requires-python"] == ">=3.11"
    classifiers = set(project["classifiers"])
    declared = {
        item.rsplit("::", 1)[1].strip()
        for item in classifiers
        if item.startswith("Programming Language :: Python :: 3.")
    }
    assert declared == {"3.11", "3.12", "3.13", "3.14"}
    optional = project["optional-dependencies"]
    assert optional["mcp"] == ["mcp>=2.4,<2.5"]
    assert "mcp>=2.4,<2.5" in optional["all"]


def test_native_python_matrices_no_longer_include_unsupported_versions() -> None:
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    matrix = (ROOT / "tools/quality/run_python_matrix.py").read_text(encoding="utf-8")
    assert "python: ['3.11', '3.12', '3.13', '3.14']" in workflow
    assert 'DEFAULT_VERSIONS = ["3.11", "3.12", "3.13", "3.14"]' in matrix
