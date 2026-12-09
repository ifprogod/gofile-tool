"""Offline MCP server double: a Gofile client stub and a server factory for tool tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")

from gofile_tool.integrations.mcp import server  # noqa: E402

PREVIEW = b"preview text"


class Client:
    """Offline Gofile double; `walk` serves one small file with a fake slice."""

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.token = kwargs.get("token", "tok")

    def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return {"data": {"id": code, "name": "safe", "type": "file", "size": len(PREVIEW)}}

    def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
        return [
            {
                "id": "child",
                "name": "file.txt",
                "size": len(PREVIEW),
                "md5": "1" * 32,
                "link": "https://store1.gofile.io/download/child/file.txt",
            }
        ]

    def download(self, code: str, destination: Any, **kwargs: Any) -> list[dict[str, Any]]:
        self.download_kwargs = kwargs
        return [{"ok": True}]


def make_server(tmp_path: Path, **kwargs: Any) -> Any:
    kwargs.setdefault("client_factory", Client)
    kwargs.setdefault("token", "tok")
    return server.create_server(tmp_path, **kwargs)
