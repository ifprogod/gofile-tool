"""MCP server: policy values must be finite and bounded; malformed metadata is tolerated."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError

pytest.importorskip("mcp")

from gofile_tool.integrations.mcp.server import create_server  # noqa: E402


def test_mcp_policy_values_must_be_finite_and_bounded(tmp_path: Path) -> None:
    invalid: list[dict[str, Any]] = [
        {"request_timeout": 0},
        {"request_timeout": float("nan")},
        {"request_timeout": float("inf")},
        {"request_timeout": True},
        {"request_timeout": "5"},
        {"request_timeout": 10**400},
        {"operation_deadline": -1},
        {"download_workers": 0},
        {"download_segments": 0},
        {"download_rate": -1},
        {"retries": -0.5},
        {"max_file_bytes": -1},
        {"max_result_bytes": 0},
    ]
    for kwargs in invalid:
        with pytest.raises(GofileError) as caught:
            create_server(tmp_path, **kwargs)
        assert caught.value.code == "INVALID_INPUT", kwargs
    # An unbounded file size is a valid policy; the result ceiling stays bounded.
    create_server(tmp_path, max_file_bytes=None, max_result_bytes=1024)
    create_server(tmp_path, max_file_bytes=None, retries=0, download_rate=0)


def test_mcp_info_tolerates_malformed_metadata(tmp_path: Path) -> None:
    class _Client:
        deadline = 30.0

        def __init__(self, payload: Any) -> None:
            self.payload = payload

        def require_owner(self) -> None:
            return None

        def info(self, *args: Any, **kwargs: Any) -> Any:
            return self.payload

    def server_for(payload: Any) -> Any:
        return create_server(
            tmp_path,
            allow_network=True,
            token="tok",
            client_factory=lambda **kw: _Client(payload),
        )

    async def scenario() -> None:
        result = await server_for({"data": "not-an-object"}).call_tool(
            "gofile_info", {"content": "code123"}
        )
        assert result.is_error is True
        assert result.structured_content["error"]["code"] == "SCHEMA_ERROR"

        result = await server_for({"data": {"id": "f", "children": "oops"}}).call_tool(
            "gofile_info", {"content": "code123"}
        )
        assert result.is_error is False
        assert result.structured_content["data"]["children"] == []

        payload = {
            "data": {"id": "f", "children": ["junk", {"id": "c1", "name": "a", "secret": "s"}]},
            "metadata": "bad",
        }
        result = await server_for(payload).call_tool("gofile_info", {"content": "code123"})
        assert result.structured_content["data"]["children"] == [{"id": "c1", "name": "a"}]
        assert result.structured_content["data"]["pagination"]["has_next_page"] is None

    asyncio.run(scenario())
