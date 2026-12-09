"""MCP server tools: policy errors, tree/account/pack/repo, resources, download/upload, job status."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError


class McpClient:
    """Offline Gofile double used by the MCP server tool tests."""

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.token = kwargs.get("token", "tok")
        self.uploaded: list[tuple[str, str | None]] = []
        self.downloaded: list[tuple[str, Any]] = []

    def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "data": {
                "id": code,
                "name": "safe",
                "type": "folder",
                "size": 10,
                "md5": "0" * 32,
                "children": {
                    "child": {"id": "child", "name": "file", "size": 10, "md5": "1" * 32},
                },
            },
            "metadata": {"hasNextPage": False, "totalCount": 1},
        }

    def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
        return [
            {
                "id": "child",
                "name": "file.txt",
                "size": 10,
                "md5": "1" * 32,
                "_parts": ["nested"],
                "link": "https://store1.gofile.io/download/child/file.txt",
            }
        ]

    def download(self, code: str, destination: Any, **kwargs: Any) -> list[dict[str, Any]]:
        self.downloaded.append((code, destination))
        return [{"ok": True}]

    def upload(self, path: Any, folder_id: str | None = None, **kwargs: Any) -> dict[str, Any]:
        self.uploaded.append((str(path), folder_id))
        return {
            "ok": True,
            "file_id": "uploaded-1",
            "size": 5,
            "sha256": "2" * 64,
            "md5": "3" * 32,
            "verified_remote": True,
        }

    def manage(self, action: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "status": "ok",
            "data": {
                "id": "acct",
                "tier": "free",
                "rootFolder": "root1",
                "statsCurrent": {"storage": 10, "fileCount": 1, "folderCount": 2},
                "ipTraffic": {},
            },
        }

    def close(self) -> None:
        return None


def _mcp_server(**kwargs: Any) -> Any:
    pytest.importorskip("mcp")
    from gofile_tool.integrations.mcp import server as mcp_server

    return mcp_server


def test_mcp_server_policy_errors(tmp_path: Path) -> None:
    server_mod = _mcp_server()
    with pytest.raises(GofileError, match="require an existing GOFILE_TOKEN"):
        server_mod.create_server(tmp_path, allow_account=True)
    with pytest.raises(GofileError, match="Downloads require explicit network permission"):
        server_mod.create_server(tmp_path, download_root=tmp_path)
    with pytest.raises(GofileError, match="require --allow-network"):
        server_mod.create_server(tmp_path, allow_tree=True, token="tok")
    with pytest.raises(GofileError, match="upload-folder-id"):
        server_mod.create_server(tmp_path, allow_upload=True, token="tok", allow_network=True)
    with pytest.raises(GofileError, match="max_plan_files"):
        server_mod.create_server(tmp_path, max_plan_files=0)


def test_mcp_server_tree_account_pack_repo_and_resource(tmp_path: Path) -> None:
    server_mod = _mcp_server()
    payload = b"preview text"
    blob = "https://store1.gofile.io/download/child/file.txt"

    class ResourceClient(McpClient):
        def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            return [
                {
                    "id": "child",
                    "name": "file.txt",
                    "size": len(payload),
                    "md5": "1" * 32,
                    "link": blob,
                    "_parts": [],
                }
            ]

    original = server_mod.resources.fetch_remote_slice

    def _fake_slice(client: Any, link: str, offset: int, length: int) -> bytes:
        return payload[offset : offset + length]

    server_mod.resources.fetch_remote_slice = _fake_slice
    try:
        mcp = server_mod.create_server(
            tmp_path,
            allow_network=True,
            allow_tree=True,
            allow_account=True,
            allow_pack=True,
            allow_repo=True,
            allow_resources=True,
            token="tok",
            client_factory=ResourceClient,
        )

        async def exercise() -> None:
            tools = await mcp.list_tools()
            names = {tool.name for tool in tools}
            assert {
                "gofile_tree",
                "gofile_quota",
                "gofile_dedup",
                "gofile_pack_inspect",
                "gofile_repo_snapshots",
            } <= names

            tree = await mcp.call_tool("gofile_tree", {"content": "fixture"})
            assert tree.structured_content["data"]["count"] == 1
            assert tree.structured_content["data"]["files"][0]["path"] == "file.txt"

            quota = await mcp.call_tool("gofile_quota", {})
            assert quota.structured_content["data"]["storage_bytes"] == 10

            templates = await mcp.list_resource_templates()
            assert templates

            content = await mcp.read_resource("gofile://content/fixture")
            payload_text = content[0].content if isinstance(content, tuple) else content
            assert "preview text" in str(payload_text)

        asyncio.run(exercise())
    finally:
        server_mod.resources.fetch_remote_slice = original


def test_mcp_server_resource_listing_and_pack_repo_errors(tmp_path: Path) -> None:
    server_mod = _mcp_server()

    class ListingClient(McpClient):
        def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            return [
                {"id": "a", "name": "a.txt", "size": 3, "md5": "1" * 32, "_parts": []},
                {"id": "b", "name": "b.txt", "size": 4, "md5": "2" * 32, "_parts": []},
            ]

    mcp = server_mod.create_server(
        tmp_path,
        allow_network=True,
        allow_resources=True,
        allow_pack=True,
        allow_repo=True,
        token="tok",
        client_factory=ListingClient,
    )

    async def exercise() -> None:
        content = await mcp.read_resource("gofile://content/fixture")
        payload_text = content[0].content if isinstance(content, tuple) else content
        assert "file_count" in str(payload_text)

        pack = await mcp.call_tool("gofile_pack_inspect", {"content": "fixture"})
        assert pack.is_error
        repo = await mcp.call_tool("gofile_repo_snapshots", {"folder_id": "fixture"})
        assert repo.is_error

    asyncio.run(exercise())


def test_mcp_server_download_and_upload_tools(tmp_path: Path) -> None:
    server_mod = _mcp_server()
    source = tmp_path / "upload.txt"
    source.write_text("upload me")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    mcp = server_mod.create_server(
        tmp_path,
        download_root=out_dir,
        allow_network=True,
        allow_upload=True,
        upload_folder_id="folder1",
        token="tok",
        client_factory=McpClient,
    )

    async def exercise() -> None:
        download = await mcp.call_tool("gofile_download", {"content": "fixture"})
        assert download.structured_content["data"]["completed"] == 1

        upload = await mcp.call_tool("gofile_upload", {"source": "upload.txt"})
        assert upload.structured_content["data"]["file_id"] == "uploaded-1"

        missing = await mcp.call_tool("gofile_upload", {"source": "missing.txt"})
        assert missing.is_error

        bad_dir = await mcp.call_tool(
            "gofile_download", {"content": "fixture", "directory": "missing"}
        )
        assert bad_dir.is_error

    asyncio.run(exercise())


def test_mcp_server_job_status_alias_and_upload_limit(tmp_path: Path) -> None:
    server_mod = _mcp_server()
    source = tmp_path / "big.bin"
    source.write_bytes(b"x" * 100)
    job = tmp_path / "job"
    job.mkdir()
    (job / "state.part.json").write_text(
        json.dumps({"version": 1, "files": {"a": {"state": "done"}}, "inflight": None})
    )

    mcp = server_mod.create_server(
        tmp_path,
        download_root=tmp_path,
        allow_network=True,
        allow_upload=True,
        upload_folder_id="folder1",
        token="tok",
        max_file_bytes=10,
        client_factory=McpClient,
    )

    async def exercise() -> None:
        status = await mcp.call_tool("gofile_job_status", {"job_dir": "job"})
        assert status.structured_content["data"]["version"] == 1

        too_big = await mcp.call_tool("gofile_upload", {"source": "big.bin"})
        assert too_big.is_error

    asyncio.run(exercise())


def test_mcp_server_dedup_job_status_error_and_segmented_download(tmp_path: Path) -> None:
    server_mod = _mcp_server()
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    class DedupClient(McpClient):
        def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            return []

    mcp = server_mod.create_server(
        tmp_path,
        download_root=out_dir,
        allow_network=True,
        allow_account=True,
        download_segments=2,
        token="tok",
        client_factory=DedupClient,
    )

    async def exercise() -> None:
        bad_job = await mcp.call_tool("gofile_job_status", {"directory": "a", "job_dir": "b"})
        assert bad_job.is_error

        dl = await mcp.call_tool("gofile_download", {"content": "fixture"})
        assert dl.structured_content["data"]["completed"] == 1

        await mcp.call_tool("gofile_dedup", {"folder_id": "root1"})

    asyncio.run(exercise())
