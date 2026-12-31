"""Local-only MCP tools: upload planning and job status."""

import threading
from typing import Annotated, Any, Optional

from mcp.types import CallToolResult
from pydantic import Field

from gofile_tool import GofileError
from gofile_tool.integrations.mcp.policy import allowed_path, journal_summary
from gofile_tool.transfers.upload_plan import plan_upload

from .context import _ServerContext
from .limits import MAX_SCAN_DEPTH, MAX_SCAN_ENTRIES
from .models import PathInput


def register_local_tools(ctx: _ServerContext) -> None:
    """Register the tools that read the local filesystem and never touch the network."""
    FileLimit = Annotated[int, Field(strict=True, ge=1, le=ctx.max_plan_files)]
    default_max_files: FileLimit = min(100, ctx.max_plan_files)

    @ctx.server.tool(title="Plan an upload", annotations=ctx.local)
    async def gofile_plan_upload(
        source: Annotated[
            PathInput, Field(description="Path inside the granted read root; `.` is the root.")
        ] = ".",
        max_files: Annotated[
            FileLimit, Field(description="Upper bound on the files listed in the plan.")
        ] = default_max_files,
    ) -> CallToolResult:
        """Preview local upload metadata only; no payload reads, network or upload."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Plan the upload of `source` and return the file count, paths, and sizes."""
            plan = plan_upload(
                allowed_path(ctx.root, source),
                recursive=True,
                max_files=max_files,
                max_entries=MAX_SCAN_ENTRIES,
                max_depth=MAX_SCAN_DEPTH,
            )
            return {
                "total": plan["total"],
                "files": [{key: item[key] for key in ("path", "size")} for item in plan["files"]],
            }

        return await ctx.run_tool("gofile_plan_upload", operation)

    @ctx.server.tool(title="Upload job status", annotations=ctx.local)
    async def gofile_job_status(
        directory: Annotated[
            Optional[PathInput],
            Field(description="Job directory inside the granted read root."),
        ] = None,
        job_dir: Annotated[
            Optional[PathInput],
            Field(description="Alias of `directory`; both must agree when given together."),
        ] = None,
    ) -> CallToolResult:
        """Read a bounded journal summary (accepts `directory` or `job_dir` alias)."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Return the journal summary for the requested job directory."""
            chosen = directory if directory is not None else job_dir
            if chosen is None or (
                directory is not None and job_dir is not None and directory != job_dir
            ):
                raise GofileError("INVALID_INPUT", "Provide `directory` (or `job_dir`)")
            return journal_summary(allowed_path(ctx.root, chosen))

        return await ctx.run_tool("gofile_job_status", operation)
