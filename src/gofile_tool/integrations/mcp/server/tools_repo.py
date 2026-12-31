"""Pack and backup repository MCP tools."""

import os
import threading
from typing import Annotated, Any, Optional

from mcp.types import CallToolResult
from pydantic import Field

from gofile_tool import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.transfers.pack import pack_inspect
from gofile_tool.transfers.repo import repo_snapshots

from .context import _ServerContext
from .models import CONTENT_DESC, FOLDER_DESC, KeyEnvInput


def register_pack_tools(ctx: _ServerContext) -> None:
    """Register the remote pack inspection tool enabled by `--allow-pack`."""

    @ctx.server.tool(title="Inspect a pack", annotations=ctx.remote)
    async def gofile_pack_inspect(content: CONTENT_DESC) -> CallToolResult:
        """Inspect a remote `.gftpack` manifest, Merkle digest, and Reed-Solomon healability."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Inspect the remote pack manifest and return its report."""
            with ctx.client(cancel) as c:
                return pack_inspect(c, normalize_code(content), password=ctx.password)

        return await ctx.run_tool("gofile_pack_inspect", operation)


def register_repo_tools(ctx: _ServerContext) -> None:
    """Register the backup snapshot listing enabled by `--allow-repo`."""

    @ctx.server.tool(title="Backup snapshots", annotations=ctx.remote)
    async def gofile_repo_snapshots(
        folder_id: FOLDER_DESC,
        key_env: Annotated[
            Optional[KeyEnvInput],
            Field(description="Environment variable holding the repository key, not the key."),
        ] = None,
    ) -> CallToolResult:
        """List FastCDC backup snapshots in `folder_id`.

        For an encrypted repository, `key_env` names the server environment variable that holds the
        passphrase; the secret never crosses the protocol.
        """

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """List repository snapshots, reading the passphrase from the named variable."""
            passphrase = None
            if key_env is not None:
                passphrase = os.environ.get(key_env, "").strip()
                if not passphrase:
                    raise GofileError(
                        "INVALID_INPUT",
                        f"key_env {key_env} is not set or empty in environment",
                    )
            with ctx.client(cancel) as c:
                return repo_snapshots(c, normalize_code(folder_id), passphrase=passphrase)

        return await ctx.run_tool("gofile_repo_snapshots", operation)
