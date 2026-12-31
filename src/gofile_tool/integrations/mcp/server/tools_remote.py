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
from .models import (
    CONTENT_DESC,
    FOLDER_DESC,
    PageInput,
    PageSizeInput,
    PathInput,
    SearchInput,
    TimeInput,
)

_MATCH_FIELDS = ("id", "name", "type", "size", "md5")
_CONTAINER_KEYS = ("contents", "children", "items", "data")


def _item_list(value: Any) -> Optional[list[Mapping[str, Any]]]:
    """Return the mapping items inside one payload container, or `None` if it is not one."""
    if isinstance(value, Mapping):
        return [item for item in value.values() if isinstance(item, Mapping)]
    if isinstance(value, (list, tuple)):
        return [item for item in value if isinstance(item, Mapping)]
    return None


def _search_items(payload: Any) -> list[Mapping[str, Any]]:
    """Return every content item the search payload carries, in service order."""
    if not isinstance(payload, Mapping):
        return _item_list(payload) or []
    for key in _CONTAINER_KEYS:
        items = _item_list(payload.get(key))
        if items is not None:
            return items
    return [payload] if "id" in payload else []


def register_network_tools(ctx: _ServerContext) -> None:
    """Register the content metadata tool enabled by `--allow-network`."""

    @ctx.server.tool(title="Content metadata", annotations=ctx.remote)
    async def gofile_info(
        content: CONTENT_DESC,
        page: Annotated[PageInput, Field(description="1-based metadata page number.")] = 1,
        page_size: Annotated[
            PageSizeInput, Field(description="Entries per page (1..1000).")
        ] = METADATA_PAGE_SIZE,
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

    @ctx.server.tool(title="List a content tree", annotations=ctx.remote)
    async def gofile_tree(
        content: CONTENT_DESC,
        include: Annotated[
            Optional[PathInput], Field(description="Glob of paths to keep, e.g. `**/*.mp4`.")
        ] = None,
        exclude: Annotated[
            Optional[PathInput],
            Field(description="Glob of paths to drop, applied after `include`."),
        ] = None,
        max_files: Annotated[
            FileLimit, Field(description="Upper bound on the files returned.")
        ] = default_max_files,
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

    @ctx.server.tool(title="Account quota", annotations=ctx.remote)
    async def gofile_quota() -> CallToolResult:
        """Read storage usage and 30-day sliding `ipTraffic` usage summary."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Return the account storage and traffic usage summary."""
            with ctx.client(cancel) as c:
                return compute_quota(c)

        return await ctx.run_tool("gofile_quota", operation)

    @ctx.server.tool(title="Duplicate audit", annotations=ctx.remote)
    async def gofile_dedup(
        folder_id: FOLDER_DESC,
        recursive: Annotated[
            bool, Field(description="Walk subfolders as well as the folder itself.")
        ] = True,
        same_name: Annotated[
            bool, Field(description="Only report duplicates that also share a file name.")
        ] = False,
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

    FileLimit = Annotated[int, Field(strict=True, ge=1, le=ctx.max_plan_files)]
    default_max_files: FileLimit = min(100, ctx.max_plan_files)

    @ctx.server.tool(title="Search a folder", annotations=ctx.remote)
    async def gofile_search(
        folder_id: FOLDER_DESC,
        query: Annotated[
            SearchInput, Field(description="Case-insensitive substring matched against names.")
        ],
        created_after: Annotated[
            Optional[TimeInput],
            Field(description="Epoch milliseconds; keep entries created at or after it."),
        ] = None,
        created_before: Annotated[
            Optional[TimeInput],
            Field(description="Epoch milliseconds; keep entries created at or before it."),
        ] = None,
        max_files: Annotated[
            FileLimit, Field(description="Upper bound on the matches returned.")
        ] = default_max_files,
    ) -> CallToolResult:
        """Search an owned folder by name (`id`, `name`, `type`, `size`, `md5`); no links."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Run one bounded search and return redacted match records."""
            with ctx.client(cancel) as c:
                payload = c.search(
                    normalize_code(folder_id),
                    query,
                    password=ctx.password,
                    created_after=created_after,
                    created_before=created_before,
                )
            items = _search_items(payload)
            matches = [
                {key: item[key] for key in _MATCH_FIELDS if key in item}
                for item in items[:max_files]
            ]
            return {
                "folder_id": normalize_code(folder_id),
                "query": query,
                "count": len(matches),
                "truncated": len(items) > max_files,
                "files": matches,
            }

        return await ctx.run_tool("gofile_search", operation)

    @ctx.server.tool(title="Download links", annotations=ctx.remote)
    async def gofile_links(
        content: CONTENT_DESC,
        max_files: Annotated[
            FileLimit, Field(description="Upper bound on the links returned.")
        ] = default_max_files,
    ) -> CallToolResult:
        """List the current download links of a content id; treat every URL as a credential."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Walk the content and return its bounded link records."""
            with ctx.client(cancel) as c:
                items = c.walk(normalize_code(content), password=ctx.password)
            selected = [
                item
                for item in items
                if isinstance(item, Mapping) and isinstance(item.get("link"), str)
            ]
            links = [
                {"id": item.get("id"), "name": item.get("name"), "url": item.get("link")}
                for item in selected[:max_files]
            ]
            result: dict[str, Any] = {
                "count": len(links),
                "truncated": len(selected) > max_files,
                "links": links,
            }
            if not links:
                result["notice"] = (
                    "No download link is exposed for this content; it may be a folder, "
                    "private, or expired."
                )
            else:
                result["warning"] = (
                    "Links may expire; cookies and service access rules still apply. "
                    "Treat every URL as a credential."
                )
            return result

        return await ctx.run_tool("gofile_links", operation)
