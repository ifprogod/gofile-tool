"""Guard security and compatibility statements that must track the code."""

from pathlib import Path

from gofile_tool.api.transport import _SAFE_API_STATUSES

ROOT = Path(__file__).resolve().parents[3]


def test_reference_documents_known_safe_api_statuses():
    for name in ("docs/reference/automation_contract.md",):
        text = (ROOT / name).read_text()
        for status in _SAFE_API_STATUSES:
            assert f"`{status}`" in text, (name, status)


def test_reference_and_mcp_install_do_not_recommend_stale_behavior():
    cli = (ROOT / "docs/reference/cli.md").read_text()
    mcp = (ROOT / "docs/guides/mcp.vi.md").read_text()
    migration = (ROOT / "docs/guides/migration.md").read_text()
    assert "including guest-account minting" not in cli
    assert "killed on expiry" not in cli
    assert "gofile_tool-0.2.0-py3-none-any.whl" not in mcp
    assert "SCHEMA_VIOLATION" not in migration


def _module_counts() -> tuple[int, int]:
    """Return (runtime ``.py`` files, package ``__init__.py`` files) under ``src``."""
    runtime = ROOT / "src" / "gofile_tool"
    files = list(runtime.rglob("*.py"))
    return len(files), sum(1 for path in files if path.name == "__init__.py")


def _test_counts() -> dict[str, int]:
    """Return test-module counts per group plus the total."""
    tests = ROOT / "tests"
    groups = {
        "unit": tests / "unit",
        "contract": tests / "contract",
        "security": tests / "security",
        "integration": tests / "integration",
    }
    counts = {name: len(list(path.rglob("test_*.py"))) for name, path in groups.items()}
    counts["total"] = sum(counts.values())
    return counts


def test_documented_module_counts_match_the_tree():
    """README, architecture and testing pages must not drift from the real file counts."""
    modules, packages = _module_counts()
    tests = _test_counts()
    readme = (ROOT / "README.md").read_text()
    readme_vi = (ROOT / "README.vi.md").read_text()
    architecture = (ROOT / "docs/development/architecture.md").read_text()
    architecture_vi = (ROOT / "docs/development/architecture.vi.md").read_text()
    testing = (ROOT / "docs/development/testing.md").read_text()
    workspace = (ROOT / "docs/development/workspace.md").read_text()
    assert f"`{modules}` runtime modules in `{packages}` packages" in readme
    assert f"# {modules} module runtime, {packages} package" in readme_vi
    assert f"(`{modules}` runtime modules)" in architecture
    assert f"(`{modules}` module runtime)" in architecture_vi
    assert f"`{modules}` strictly typed runtime modules" in workspace
    row = (
        f"`tests/`, `{tests['total']}` modules: unit (`{tests['unit']}`), "
        f"contract (`{tests['contract']}`), security (`{tests['security']}`), "
        f"integration (`{tests['integration']}`),"
    )
    assert row in readme
    assert (
        f"# {tests['total']} module: unit ({tests['unit']}) · contract ({tests['contract']})"
        f" · security ({tests['security']}) · integration ({tests['integration']})"
    ) in readme_vi
    for group in ("unit", "contract", "security", "integration"):
        assert f"| `tests/{group}/` | `{tests[group]}` |" in testing, group
    assert f"| **Total** | **`{tests['total']}`** |" in testing
    assert f"- `tests/`: `{tests['total']}` test modules in four groups" in workspace
