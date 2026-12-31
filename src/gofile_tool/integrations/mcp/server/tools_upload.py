"""Download-to-disk and upload MCP tools."""

import threading
from pathlib import Path
from typing import Annotated, Any, Optional, cast

from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import Field

from gofile_tool import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.integrations.mcp.policy import allowed_path

from .context import _ServerContext
from .models import CONTENT_DESC, PathInput
from .progress import run_with_transfer_progress


def register_output_tools(ctx: _ServerContext) -> None:
    """Register the download tool enabled by a configured `--download-root`."""
    FileLimit = Annotated[int, Field(strict=True, ge=1, le=ctx.max_plan_files)]
    default_max_files: FileLimit = min(100, ctx.max_plan_files)
    destination_root = cast(Path, ctx.output)

    @ctx.server.tool(
        title="Download content",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=True,
        ),
    )
    async def gofile_download(
        content: CONTENT_DESC,
        directory: Annotated[
            PathInput, Field(description="Destination directory under the granted download root.")
        ] = ".",
        max_files: Annotated[
            FileLimit, Field(description="Upper bound on the files written.")
        ] = default_max_files,
        context: Optional[Context] = None,
    ) -> CallToolResult:
        """Download authorized content under the granted output root; never overwrite collisions."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Download into the granted output directory and return a bounded result summary."""
            destination = allowed_path(destination_root, directory)
            if not destination.is_dir():
                raise GofileError("INVALID_INPUT", "Output subdirectory must already exist")
            dl_kwargs: dict[str, Any] = {
                "workers": ctx.download_workers,
                "password": ctx.password,
                "max_files": max_files,
                "max_size": ctx.max_file_bytes,
                "discard_on_cancel": True,
            }
            if ctx.download_segments > 1:
                dl_kwargs["segments"] = ctx.download_segments
            with ctx.client(cancel) as c:
                files = c.download(normalize_code(content), destination, **dl_kwargs)
                failed = sum(item.get("ok") is not True for item in files)
                if failed:
                    raise GofileError("PARTIAL_FAILURE", "Inspect output before retrying")
                if not files:
                    # An empty result is returned only when the content itself has no files.
                    if c.walk(normalize_code(content), password=ctx.password):
                        raise GofileError(
                            "INVALID_INPUT",
                            "Every candidate file exceeds the operator --max-file-bytes limit",
                        )
                    return {
                        "completed": 0,
                        "failed": 0,
                        "empty": True,
                        "selection": {
                            "max_files": max_files,
                            "max_file_bytes": ctx.max_file_bytes,
                        },
                        "notice": "The content contains no files.",
                    }
            return {
                "completed": len(files),
                "failed": 0,
                "selection": {"max_files": max_files, "max_file_bytes": ctx.max_file_bytes},
                "notice": "Files larger than the per-file limit are excluded, not downloaded.",
            }

        return await run_with_transfer_progress(
            context,
            ctx.progress_enabled,
            "download",
            lambda: ctx.run_tool("gofile_download", operation),
        )


def register_upload_tools(ctx: _ServerContext) -> None:
    """Register the single-file upload enabled by `--allow-upload` with a scoped folder."""
    target_folder_id = cast(str, ctx.scoped_folder)

    @ctx.server.tool(
        title="Upload a file",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=True,
        ),
    )
    async def gofile_upload(
        source: Annotated[
            PathInput, Field(description="Regular file inside the granted read root to upload.")
        ],
        context: Optional[Context] = None,
    ) -> CallToolResult:
        """Upload one regular file inside `read_root` into the operator's scoped `upload_folder_id`."""

        def operation(cancel: threading.Event) -> dict[str, Any]:
            """Upload one regular file to the scoped folder and return its verified metadata."""
            src = allowed_path(ctx.root, source)
            if not src.is_file():
                raise GofileError("INVALID_INPUT", "Source must be an existing regular file")
            if ctx.max_file_bytes is not None and src.stat().st_size > ctx.max_file_bytes:
                raise GofileError("INVALID_INPUT", "File exceeds operator --max-file-bytes")
            with ctx.client(cancel) as c:
                res = c.upload(src, folder_id=target_folder_id, public=False)
            return {
                "ok": True,
                "file_id": res.get("file_id"),
                "folder_id": target_folder_id,
                "size": res.get("size"),
                "sha256": res.get("sha256"),
                "md5": res.get("md5"),
                "verified_remote": res.get("verified_remote"),
            }

        return await run_with_transfer_progress(
            context,
            ctx.progress_enabled,
            "upload",
            lambda: ctx.run_tool("gofile_upload", operation),
        )
