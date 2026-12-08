"""MCP policy branches: sqlite summary, operation runner, server tools over a fake client."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import GofileError
from gofile_tool.integrations.mcp.policy import _sqlite_summary


def test_mcp_policy_summary_and_server_validation_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # Bad version in sqlite snapshot:
    bad_ver_db = tmp_path / "bad_ver.sqlite3"
    conn = sqlite3.connect(bad_ver_db)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT INTO meta VALUES ('version', '99')")
    conn.commit()
    conn.close()

    # Corrupt sqlite file:
    corrupt_db = tmp_path / "corrupt.sqlite3"
    corrupt_db.write_bytes(b"not a sqlite file at all")

    # MCP execution, policy, and server edge branches:
    pytest.importorskip("mcp")
    from gofile_tool.integrations.mcp.execution import OperationRunner
    from gofile_tool.integrations.mcp.server import create_server

    with pytest.raises(GofileError):
        OperationRunner(0)

    sym_db = tmp_path / "sym_state.sqlite3"
    sym_db.symlink_to(bad_ver_db)
    with pytest.raises(GofileError):
        _sqlite_summary(sym_db)
    with pytest.raises(GofileError):
        _sqlite_summary(bad_ver_db)
    with pytest.raises(GofileError):
        _sqlite_summary(corrupt_db)

    bad_state_db = tmp_path / "bad_state.sqlite3"
    conn = sqlite3.connect(bad_state_db)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("CREATE TABLE files (path TEXT PRIMARY KEY, state TEXT)")
    conn.execute("INSERT INTO meta VALUES ('version', '1')")
    conn.execute("INSERT INTO files VALUES ('a', 'weird')")
    conn.commit()
    conn.close()
    with pytest.raises(GofileError):
        _sqlite_summary(bad_state_db)

    # create_server validation branches + tool execution branches:
    with pytest.raises(GofileError):
        create_server(tmp_path, allow_network=False, allow_tree=True, token="tok")
    with pytest.raises(GofileError):
        create_server(tmp_path, allow_network=True, allow_upload=True, token="tok")
    with pytest.raises(GofileError):
        create_server(tmp_path, max_plan_files=0)


def test_mcp_server_tools_over_a_fake_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # MCP execution, policy, and server edge branches:
    pytest.importorskip("mcp")
    from gofile_tool.integrations.mcp.server import create_server

    dl_dir = tmp_path / "mcp_dl"
    dl_dir.mkdir(mode=0o700)
    small_f = tmp_path / "small.bin"
    small_f.write_bytes(b"12345")

    class MCPClient:
        deadline = 30.0

        def require_owner(self) -> None:
            return None

        def info(self, *_: Any, **__: Any) -> dict[str, Any]:
            return {"data": {"type": "folder", "children": {}}, "metadata": {"hasNextPage": False}}

        def download(self, *_: Any, **kw: Any) -> list[dict[str, Any]]:
            assert kw["segments"] == 4
            return [{"file": "x", "ok": True}]

        def upload(self, *_: Any, **__: Any) -> dict[str, Any]:
            return {"file_id": "fid", "size": 5, "sha256": "s"}

    srv = create_server(
        tmp_path,
        download_root=dl_dir,
        allow_network=True,
        allow_account=True,
        allow_tree=True,
        allow_upload=True,
        upload_folder_id="folder123",
        token="tok",
        max_file_bytes=3,
        download_segments=4,
        client_factory=lambda **kw: MCPClient(),
    )

    async def _exercise_mcp() -> None:
        r1 = await srv.call_tool("gofile_job_status", {"directory": "a", "job_dir": "b"})
        assert r1.is_error is True
        r2 = await srv.call_tool("gofile_dedup", {"folder_id": "folder123"})
        assert r2.is_error is False
        r3 = await srv.call_tool("gofile_download", {"content": "code123", "directory": "."})
        assert r3.is_error is False
        r4 = await srv.call_tool("gofile_upload", {"source": "no_such_file.bin"})
        assert r4.is_error is True
        r5 = await srv.call_tool("gofile_upload", {"source": "small.bin"})
        assert r5.is_error is True

    asyncio.run(_exercise_mcp())
