"""Network MCP tools: content info, folder tree, quota, and duplicate audit."""

import threading
from collections.abc import Mapping
from typing import Annotated, Any, Optional

from mcp.types import CallToolResult
from pydantic import Field

from gofile_tool import GofileError
from gofile_tool.api.dedup import dedup_folder
from gofile_tool.api.quota import compute_quota
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.transfers.planning import select_files

from .context import _ServerContext
from .limits import METADATA_PAGE_SIZE
from .models import CodeInput, PageInput, PageSizeInput, PathInput


def register_network_tools(ctx: _ServerContext) -> None:
    """Register the content metadata tool enabled by `--allow-network`."""

    @ctx.server.tool(annotations=ctx.remote)
    async def gofile_info(
        content: CodeInput,
        page: PageInput = 1,
        page_size: PageSizeInput = METADATA_PAGE_SIZE,
    ) -> CallToolResult:
        """Read a paginated metadata page (`page`, `page_size`) without leaking secrets."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Read one metadata page and return a bounded summary of it and its children."""
            with ctx.client(cancel) as c:
                resp = c.info(
                    normalize_code(content), page=page, page_size=page_size, password=ctx.password
                )
            metadata = resp.get("data")
            if not isinstance(metadata, dict):
                raise GofileError("SCHEMA_ERROR", "Gofile metadata response has no object")
            fields = ("id", "type", "name", "size", "md5")

            def summary(item: Mapping[str, Any]) -> dict[str, Any]:
                """Return the allowed metadata fields present in `item`."""
                return {key: item[key] for key in fields if key in item}

            data = summary(metadata)
            children = metadata.get("children") or {}
            if not isinstance(children, (dict, list, tuple)):
                children = {}
            values = children.values() if isinstance(children, dict) else children
            data["children"] = [summary(item) for item in values if isinstance(item, Mapping)]
            meta = resp.get("metadata") if isinstance(resp, dict) else None
            data["pagination"] = {
                "page": page,
                "page_size": page_size,
                "has_next_page": meta.get("hasNextPage") if isinstance(meta, dict) else None,
                "total_count": meta.get("totalCount") if isinstance(meta, dict) else None,
            }
            return data

        return await ctx.run_tool("gofile_info", operation)


def register_tree_tools(ctx: _ServerContext) -> None:
    """Register the recursive folder listing enabled by `--allow-tree`."""
    FileLimit = Annotated[int, Field(strict=True, ge=1, le=ctx.max_plan_files)]
    default_max_files: FileLimit = min(100, ctx.max_plan_files)

    @ctx.server.tool(annotations=ctx.remote)
    async def gofile_tree(
        content: CodeInput,
        include: Optional[PathInput] = None,
        exclude: Optional[PathInput] = None,
        max_files: FileLimit = default_max_files,
    ) -> CallToolResult:
        """List nested files recursively (`id`, `path`, `size`, `md5`) without secret links."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Walk the folder, apply the selection, and return bounded file records."""
            with ctx.client(cancel) as c:
                items = c.walk(normalize_code(content), password=ctx.password)
            selected = select_files(
                items,
                include=include,
                exclude=exclude,
                min_size=0,
                max_size=ctx.max_file_bytes,
                max_files=max_files,
            )
            return {
                "count": len(selected),
                "files": [
                    {
                        "id": f.get("id"),
                        "path": "/".join([*(f.get("_parts") or ()), str(f.get("name") or "")]),
                        "size": f.get("size"),
                        "md5": f.get("md5"),
                    }
                    for f in selected
                ],
            }

        return await ctx.run_tool("gofile_tree", operation)


def register_account_tools(ctx: _ServerContext) -> None:
    """Register the storage usage and duplicate audit tools enabled by `--allow-account`."""

    @ctx.server.tool(annotations=ctx.remote)
    async def gofile_quota() -> CallToolResult:
        """Read storage usage and 30-day sliding `ipTraffic` usage summary."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Return the account storage and traffic usage summary."""
            with ctx.client(cancel) as c:
                return compute_quota(c)

        return await ctx.run_tool("gofile_quota", operation)

    @ctx.server.tool(annotations=ctx.remote)
    async def gofile_dedup(
        folder_id: CodeInput,
        recursive: bool = True,
        same_name: bool = False,
    ) -> CallToolResult:
        """Read-only duplicate file audit (`apply=False`) for an owned folder."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Return the read-only duplicate audit for the folder."""
            with ctx.client(cancel) as c:
                return dedup_folder(
                    c,
                    normalize_code(folder_id),
                    recursive=recursive,
                    same_name=same_name,
                    apply=False,
                )

        return await ctx.run_tool("gofile_dedup", operation)
