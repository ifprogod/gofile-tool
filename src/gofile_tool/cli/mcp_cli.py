"""`gft mcp`: run the bundled MCP server from the main executable.

The MCP server keeps its own option surface (scopes, transports, upload grants), so this command
passes every argument through unchanged instead of duplicating the parser. `gft help mcp` renders
that parser, and `gft mcp --help` reaches it too.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence


def mcp_main(argv: Sequence[str]) -> int:
    """Run the MCP server with `argv` unchanged and return its exit code."""
    from gofile_tool.integrations.mcp.console import main as console_main

    return console_main(list(argv))


if __name__ == "__main__":  # pragma: no cover - module entry point
    sys.exit(mcp_main(sys.argv[1:]))
