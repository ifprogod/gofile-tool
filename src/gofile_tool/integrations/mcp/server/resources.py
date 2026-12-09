"""MCP resource handlers for remote content."""

import json
import threading
from typing import cast

from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.gateways.range_util import fetch_remote_slice
from gofile_tool.integrations.mcp.execution import authorize_resource

from .context import _ServerContext
from .limits import MAX_RESOURCE_PREVIEW_BYTES


def register_resources(ctx: _ServerContext) -> None:
    """Register the bounded content preview enabled by `--allow-resources`."""

    @ctx.server.resource(
        "gofile://content/{code}",
        name="gofile_content_preview",
        description="Bounded read-only metadata or <=64 KiB UTF-8 preview of authorized Gofile content",
        mime_type="application/json",
    )
    async def read_gofile_resource(code: str) -> str:
        """Read one bounded preview under the resource scope, admission slot and redaction."""
        authorize_resource(ctx.scope_policy)

        def operation(cancel: threading.Event) -> str:
            """Return one bounded preview or a short file listing for the requested content."""
            with ctx.client(cancel) as c:
                norm = normalize_code(code)
                items = c.walk(norm, password=ctx.password)
                if len(items) == 1 and int(items[0].get("size") or 0) <= MAX_RESOURCE_PREVIEW_BYTES:
                    f = items[0]
                    sz = int(f.get("size") or 0)
                    raw = fetch_remote_slice(c, str(f.get("link") or ""), 0, sz) if sz > 0 else b""
                    return json.dumps(
                        {
                            "code": norm,
                            "name": f.get("name"),
                            "size": sz,
                            "preview_utf8": raw.decode("utf-8", errors="replace"),
                        }
                    )
                return json.dumps(
                    {
                        "code": norm,
                        "file_count": len(items),
                        "files": [
                            {"name": f.get("name"), "size": f.get("size"), "md5": f.get("md5")}
                            for f in items[:100]
                        ],
                    }
                )

        return cast(str, await ctx.runner.read(operation))
