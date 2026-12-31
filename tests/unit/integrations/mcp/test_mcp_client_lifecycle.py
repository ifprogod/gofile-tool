"""MCP server: per-call client cleanup and repo snapshot key from the environment."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")


from gofile_tool.integrations.mcp import server  # noqa: E402


class _TrackedClient:
    """Records construction and `close` calls; `info`/`walk` answer without network."""

    instances: list[_TrackedClient] = []
    close_fails = False

    def __init__(self, **kwargs: Any) -> None:
        self.closed = 0
        self.close_fails = _TrackedClient.close_fails
        _TrackedClient.instances.append(self)

    def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return {"data": {"id": code, "name": "safe", "type": "file", "size": 1}}

    def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
        return []

    def close(self) -> None:
        self.closed += 1
        if self.close_fails:
            raise RuntimeError("close failed")


class _BareClient:
    """A double without `close`, as older test factories provide."""

    def __init__(self, **kwargs: Any) -> None:
        return None

    def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return {"data": {"id": code, "name": "safe", "type": "file"}}


def _mcp_server(tmp_path: Path, client_factory: Any = _TrackedClient, **kwargs: Any) -> Any:
    return server.create_server(
        tmp_path, allow_network=True, token="tok", client_factory=client_factory, **kwargs
    )


def test_mcp_closes_each_client_when_the_call_ends(tmp_path: Path) -> None:
    _TrackedClient.instances.clear()
    _TrackedClient.close_fails = False
    mcp = _mcp_server(tmp_path, allow_account=True)

    async def exercise() -> None:
        ok = await mcp.call_tool("gofile_info", {"content": "fixture"})
        assert ok.structured_content["ok"] is True
        # `compute_quota` fails on this double; the client must still be closed.
        failed = await mcp.call_tool("gofile_quota", {})
        assert failed.is_error

    asyncio.run(exercise())
    assert len(_TrackedClient.instances) == 2
    assert [client.closed for client in _TrackedClient.instances] == [1, 1]

    # A failing `close` never turns a successful tool call into an error.
    _TrackedClient.instances.clear()
    _TrackedClient.close_fails = True
    try:
        ok = asyncio.run(_mcp_server(tmp_path).call_tool("gofile_info", {"content": "fixture"}))
    finally:
        _TrackedClient.close_fails = False
    assert ok.structured_content["ok"] is True
    assert [client.closed for client in _TrackedClient.instances] == [1]

    # A factory product without `close` is accepted.
    bare = asyncio.run(
        _mcp_server(tmp_path, client_factory=_BareClient).call_tool(
            "gofile_info", {"content": "fixture"}
        )
    )
    assert bare.structured_content["ok"] is True


def test_mcp_repo_snapshots_takes_the_key_from_the_server_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str | None] = []

    def fake_repo_snapshots(
        client: Any, folder_id: str, *, passphrase: str | None = None
    ) -> dict[str, Any]:
        calls.append(passphrase)
        return {"ok": True, "folder_id": folder_id, "count": 0, "snapshots": []}

    monkeypatch.setattr(server.tools_repo, "repo_snapshots", fake_repo_snapshots)
    monkeypatch.setenv("GFT_REPO_KEY", "  correct horse  ")
    monkeypatch.setenv("GFT_REPO_KEY_BLANK", "   ")
    mcp = _mcp_server(tmp_path, allow_repo=True)

    async def exercise() -> None:
        plain = await mcp.call_tool("gofile_repo_snapshots", {"folder_id": "fixture"})
        assert plain.structured_content["data"]["ok"] is True
        keyed = await mcp.call_tool(
            "gofile_repo_snapshots", {"folder_id": "fixture", "key_env": "GFT_REPO_KEY"}
        )
        assert keyed.structured_content["data"]["ok"] is True
        for missing in ("GFT_REPO_KEY_MISSING", "GFT_REPO_KEY_BLANK"):
            failed = await mcp.call_tool(
                "gofile_repo_snapshots", {"folder_id": "fixture", "key_env": missing}
            )
            assert failed.is_error
            assert failed.structured_content["error"]["code"] == "INVALID_INPUT"
        # A name that is not an environment variable name is refused by the argument schema, and
        # the refusal is the documented envelope instead of an SDK exception with a field path.
        refused = await mcp.call_tool(
            "gofile_repo_snapshots", {"folder_id": "fixture", "key_env": "bad name"}
        )
        assert refused.is_error is True
        assert refused.structured_content["error"]["code"] == "INVALID_INPUT"

    asyncio.run(exercise())
    assert calls == [None, "correct horse"]
