"""MCP scope enforcement and approval integration."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from gofile_tool.errors import GofileError  # noqa: E402
from gofile_tool.integrations.mcp import launcher, server  # noqa: E402
from gofile_tool.integrations.mcp.scopes import ScopePolicy  # noqa: E402


class Client:
    def __init__(self, **kwargs: object) -> None:
        pass

    def info(self, code: str, **kwargs: object) -> dict[str, object]:
        return {"data": {"id": code, "name": "safe", "type": "file", "size": 1}}


def test_mcp_scope_policy_and_tool_execution(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("fixture")
    granted = {
        "gofile:plan",
        "gofile:read",
        "gofile:account:read",
        "gofile:tree:read",
        "gofile:repo",
        "gofile:write",
    }
    policy = ScopePolicy(granted)
    mcp = server.create_server(
        tmp_path,
        download_root=tmp_path,
        allow_network=True,
        allow_account=True,
        allow_tree=True,
        allow_pack=True,
        allow_repo=True,
        allow_upload=True,
        upload_folder_id="folder",
        token="SECRET",
        client_factory=Client,
        scope_policy=policy,
    )

    async def exercise() -> None:
        plan = await mcp.call_tool("gofile_plan_upload", {})
        assert plan.structured_content["data"]["total"] == 1
        info = await mcp.call_tool("gofile_info", {"content": "fixture"})
        assert info.structured_content["data"]["id"] == "fixture"

    asyncio.run(exercise())
    with pytest.raises(GofileError):
        server.create_server(tmp_path, scope_policy=ScopePolicy({"gofile:read"}))
    with pytest.raises(GofileError):
        server.create_server(
            tmp_path,
            allow_network=True,
            token="SECRET",
            client_factory=Client,
            scope_policy=ScopePolicy({"gofile:plan"}),
        )
    approval_policy = ScopePolicy({"gofile:plan"}, require_approval={"gofile:plan"})
    with pytest.raises(GofileError):
        server.create_server(tmp_path, scope_policy=approval_policy)


def test_launcher_scopes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class Fake:
        def run(self, transport: str) -> None:
            assert transport == "stdio"

    def fake_create(*args: object, **kwargs: object) -> Fake:
        captured.update(kwargs)
        return Fake()

    monkeypatch.setattr(server, "create_server", fake_create)
    assert (
        launcher.main(
            [
                "--read-root",
                str(tmp_path),
                "--scope",
                "gofile:plan",
                "--scope",
                "gofile:read",
            ]
        )
        == 0
    )
    policy = captured["scope_policy"]
    assert isinstance(policy, ScopePolicy)
    assert policy.granted == frozenset({"gofile:plan", "gofile:read"})
    assert launcher.main(["--read-root", str(tmp_path), "--scope", "bogus"]) == 2
