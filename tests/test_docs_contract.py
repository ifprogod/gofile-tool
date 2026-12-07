"""Guard security and compatibility statements that must track the code."""

from pathlib import Path

from gofile_tool.api.transport import _SAFE_API_STATUSES

ROOT = Path(__file__).resolve().parents[1]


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
