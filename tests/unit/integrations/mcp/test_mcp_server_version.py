"""MCP server reports the package version; the owner-scoped error is localized."""

import pytest

from gofile_tool import __version__, i18n
from gofile_tool.cli import engine


@pytest.fixture(autouse=True)
def _reset_language():
    yield
    i18n.set_language("en")


def test_mcp_server_exposes_package_version_and_accurate_owner_message(tmp_path):
    """F013: MCP server reports package __version__ and owner-scoped error is accurate."""
    pytest.importorskip("mcp")
    from gofile_tool.integrations.mcp.server import create_server

    srv = create_server(tmp_path)
    lowlevel = getattr(srv, "_mcp_server", srv)
    assert getattr(lowlevel, "version", None) == __version__

    i18n.set_language("vi")
    envelope, code, _ = engine.run(["account", "--lang", "vi"])
    assert code == 3
    assert "yêu cầu quyền chủ sở hữu" in envelope["error"]["message"]
