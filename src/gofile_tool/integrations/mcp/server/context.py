"""State shared by the MCP tool registrations of one `create_server` call."""

import threading
from collections.abc import Awaitable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from mcp.server import MCPServer
from mcp.types import CallToolResult, ToolAnnotations

from gofile_tool.integrations.mcp.execution import OperationRunner


@dataclass(frozen=True)
class _ServerContext:
    """Immutable startup policy and helpers handed to every tool registration.

    Grants and limits are startup policy, not tool arguments: a tool signature exposes only the
    bounded inputs of `.models`, and everything else reaches it through this object.
    """

    server: MCPServer[Any]
    runner: OperationRunner
    root: Path
    output: Optional[Path]
    scoped_folder: Optional[str]
    scope_policy: Optional[Any]
    password: Optional[str]
    max_plan_files: int
    max_file_bytes: Optional[int]
    download_workers: int
    download_segments: int
    local: ToolAnnotations
    remote: ToolAnnotations
    run_tool: Callable[[str, Callable[[threading.Event], object]], Awaitable[CallToolResult]]
    client: Callable[[threading.Event], AbstractContextManager[Any]]
    progress_enabled: bool = False
