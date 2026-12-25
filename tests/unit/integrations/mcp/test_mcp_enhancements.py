"""MCP server enhancements: tools, resources, and bounded scans."""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.jobs.journal import open_journal


def test_mcp_server_enhancements(tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    from gofile_tool.integrations.mcp.server import create_server

    read_root = tmp_path / "read"
    dl_root = tmp_path / "dl"
    read_root.mkdir()
    dl_root.mkdir()
    (read_root / "doc.txt").write_bytes(b"mcp-upload-payload")

    # Create SQLite journal inside read_root/j1
    j1 = read_root / "j1"
    with open_journal(j1, backend="sqlite") as sj:
        sj.write(
            {
                "version": 1,
                "binding": "b",
                "directories": {"": "r"},
                "files": {"a": {"state": "done", "id": "f1"}},
                "inflight": None,
            }
        )

    class StubMCPClient:
        def __init__(self, **kw: Any) -> None:
            pass

        def info(
            self, code: str, *, page: int = 1, page_size: int = 100, password: Any = None
        ) -> dict[str, Any]:
            return {
                "data": {"id": code, "type": "folder", "name": "demo", "children": {}},
                "metadata": {"hasNextPage": True, "totalCount": 250},
            }

        def manage(self, action: str, *a: Any, **kw: Any) -> dict[str, Any]:
            return {
                "data": {
                    "id": "acc1",
                    "tier": "standard",
                    "rootFolder": "rootF",
                    "statsCurrent": {"storage": 500, "fileCount": 1, "folderCount": 1},
                    "ipTraffic": {},
                }
            }

        def download(self, code: str, out: Path, **kw: Any) -> list[dict[str, Any]]:
            return [{"ok": True}]

        def upload(self, src: Path, *, folder_id: str, public: bool = False) -> dict[str, Any]:
            return {
                "ok": True,
                "file_id": "up123",
                "size": src.stat().st_size,
                "sha256": "abc",
                "md5": "def",
                "verified_remote": True,
            }

        def require_owner(self) -> None:
            pass

        def walk(self, code: str, **kw: Any) -> list[dict[str, Any]]:
            return [{"id": "f1", "_parts": ["sub"], "name": "doc.txt", "size": 12, "md5": "abc"}]

    srv = create_server(
        read_root,
        download_root=dl_root,
        allow_network=True,
        allow_account=True,
        allow_tree=True,
        allow_upload=True,
        upload_folder_id="scopedFolder99",
        token="SECRET",
        max_plan_files=50_000,
        max_concurrent=4,
        client_factory=StubMCPClient,
    )

    async def exercise() -> None:
        tools = {t.name for t in await srv.list_tools()}
        assert tools == {
            "gofile_plan_upload",
            "gofile_job_status",
            "gofile_info",
            "gofile_tree",
            "gofile_quota",
            "gofile_dedup",
            "gofile_search",
            "gofile_links",
            "gofile_download",
            "gofile_upload",
        }
        tr = await srv.call_tool("gofile_tree", {"content": "abc"})
        assert not tr.is_error and tr.structured_content["data"]["count"] == 1
        # job_dir alias + SQLite journal support.
        js = await srv.call_tool("gofile_job_status", {"job_dir": "j1"})
        assert not js.is_error and js.structured_content["data"]["completed"] == 1

        # Paginated gofile_info
        inf = await srv.call_tool("gofile_info", {"content": "abc", "page": 2, "page_size": 50})
        assert not inf.is_error
        assert inf.structured_content["data"]["pagination"]["page"] == 2
        assert inf.structured_content["data"]["pagination"]["has_next_page"] is True

        # Quota tool
        qt = await srv.call_tool("gofile_quota", {})
        assert not qt.is_error and qt.structured_content["data"]["storage_bytes"] == 500

        # Scoped upload tool
        up = await srv.call_tool("gofile_upload", {"source": "doc.txt"})
        assert not up.is_error
        assert up.structured_content["data"]["folder_id"] == "scopedFolder99"

    asyncio.run(exercise())
