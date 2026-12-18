"""MCP prompts and the local gft:// quota/config/last-run resources."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from mcp.server.mcpserver.exceptions import ResourceError  # noqa: E402

from gofile_tool.integrations.mcp import server as mcp_server  # noqa: E402
from gofile_tool.integrations.mcp.scopes import ScopePolicy  # noqa: E402


def _text(content: object) -> str:
    """Extract the text payload from a read_resource result (list of contents)."""
    item = content[0] if isinstance(content, (list, tuple)) else content
    return str(getattr(item, "content", item))


def _server(tmp_path: Path, **kwargs: object) -> object:
    kwargs.setdefault("client_factory", object)
    kwargs.setdefault("token", "tok")
    kwargs.setdefault("allow_network", True)
    kwargs.setdefault("allow_resources", True)
    kwargs.setdefault(
        "scope_policy",
        ScopePolicy({"gofile:plan", "gofile:read", "gofile:resources", "gofile:account:read"}),
    )
    return mcp_server.create_server(tmp_path, **kwargs)  # type: ignore[arg-type]


def test_prompts_are_registered_and_return_procedures(tmp_path: Path) -> None:
    mcp = _server(tmp_path)

    async def exercise() -> None:
        prompts = await mcp.list_prompts()
        names = {p.name for p in prompts}
        assert names == {"pre-upload-checklist", "diagnose-failure", "safe-delete"}
        got = await mcp.get_prompt("diagnose-failure")
        text = str(got.messages[0].content)
        assert "error.code" in text
        assert "POLICY_DENIED" in text
        # Every prompt renders its full procedure text.
        for name, marker in (
            ("pre-upload-checklist", "--dry-run"),
            ("safe-delete", "empty-recycle"),
        ):
            rendered = await mcp.get_prompt(name)
            assert marker in str(rendered.messages[0].content)

    asyncio.run(exercise())


def test_prompts_register_without_any_grant(tmp_path: Path) -> None:
    mcp = mcp_server.create_server(
        tmp_path,
        client_factory=object,
        token=None,
        allow_network=False,
        allow_resources=False,
    )

    async def exercise() -> None:
        prompts = await mcp.list_prompts()
        assert {p.name for p in prompts} == {
            "pre-upload-checklist",
            "diagnose-failure",
            "safe-delete",
        }

    asyncio.run(exercise())


def test_config_resource_reports_policy_and_xdg_without_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    mcp = _server(tmp_path)

    async def exercise() -> None:
        text = _text(await mcp.read_resource("gft://config"))
        data = json.loads(text)
        assert data["policy"]["path"] is None
        assert data["xdg"]["state_home"] == str(tmp_path / "state")
        assert "token" not in text.lower() or "token" not in data

    asyncio.run(exercise())


def test_last_run_resource_reads_newest_intent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state" / "gofile-tool" / "intents"
    state.mkdir(parents=True)
    (state / "aaaa.json").write_text(
        json.dumps({"key": "old", "state": "done", "result": {"ok": True}}),
        encoding="utf-8",
    )
    (state / "bbbb.json").write_text(
        json.dumps({"key": "new", "state": "inflight", "kind": "tree"}),
        encoding="utf-8",
    )
    import os
    import time

    os.utime(state / "aaaa.json", (time.time() - 60, time.time() - 60))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    mcp = _server(tmp_path)

    async def exercise() -> None:
        # The store above is under XDG_STATE_HOME, so the newest record is visible.
        text = _text(await mcp.read_resource("gft://last-run"))
        data = json.loads(text)
        assert data["present"] is True
        assert data["record"]["key"] == "new"

    asyncio.run(exercise())

    # With no intents at all the resource reports absence instead of failing.
    (state / "aaaa.json").unlink()
    (state / "bbbb.json").unlink()

    async def exercise_empty() -> None:
        text = _text(await mcp.read_resource("gft://last-run"))
        assert json.loads(text) == {"present": False}

    asyncio.run(exercise_empty())


def test_quota_resource_is_gated_by_the_resources_scope(tmp_path: Path) -> None:
    from tests.support.mcp_server import Client

    policy = ScopePolicy({"gofile:plan", "gofile:read", "gofile:resources", "gofile:account:read"})
    mcp = mcp_server.create_server(
        tmp_path,
        client_factory=Client,
        token="tok",
        allow_network=True,
        allow_resources=True,
        scope_policy=policy,
    )

    async def exercise() -> None:
        # A policy narrowed after startup must still gate the read.
        policy.granted = frozenset({"gofile:plan", "gofile:read"})
        with pytest.raises(ResourceError, match="AUTH_REQUIRED"):
            await mcp.read_resource("gft://quota")

    asyncio.run(exercise())


def test_quota_resource_returns_the_quota_report(tmp_path: Path) -> None:
    from gofile_tool.api import quota as quota_module
    from tests.support.mcp_server import Client

    mcp = mcp_server.create_server(
        tmp_path,
        client_factory=Client,
        token="tok",
        allow_network=True,
        allow_resources=True,
        scope_policy=ScopePolicy(
            {"gofile:plan", "gofile:read", "gofile:resources", "gofile:account:read"}
        ),
    )

    async def exercise() -> None:
        original = quota_module.compute_quota

        def fake_quota(client: object, **kwargs: object) -> dict:
            return {"total": 1, "used": 0, "left": 1}

        quota_module.compute_quota = fake_quota  # type: ignore[assignment]
        try:
            text = _text(await mcp.read_resource("gft://quota"))
        finally:
            quota_module.compute_quota = original  # type: ignore[assignment]
        import json as json_mod

        assert json_mod.loads(text) == {"total": 1, "used": 0, "left": 1}

    asyncio.run(exercise())


def test_last_run_resource_truncates_oversized_and_flags_malformed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gofile_tool.integrations.mcp.server.limits import MAX_RESOURCE_PREVIEW_BYTES

    state = tmp_path / "state" / "gofile-tool" / "intents"
    state.mkdir(parents=True)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    (state / "big.json").write_text(
        json.dumps(
            {
                "key": "big",
                "state": "done",
                "result": {"blob": "x" * (MAX_RESOURCE_PREVIEW_BYTES + 10)},
            }
        ),
        encoding="utf-8",
    )
    mcp = _server(tmp_path)

    async def exercise() -> None:
        data = json.loads(_text(await mcp.read_resource("gft://last-run")))
        assert data["present"] is True
        assert data["truncated"] is True
        assert "head_utf8" in data

    asyncio.run(exercise())

    (state / "big.json").write_text("{not json", encoding="utf-8")

    async def exercise_malformed() -> None:
        data = json.loads(_text(await mcp.read_resource("gft://last-run")))
        assert data["malformed"] is True

    asyncio.run(exercise_malformed())


def test_last_run_resource_ignores_symlinked_intents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A symlink planted in the state dir must never be followed by gft://last-run."""
    state = tmp_path / "state" / "gofile-tool" / "intents"
    state.mkdir(parents=True)
    secret = tmp_path / "secret.json"
    secret.write_text(json.dumps({"key": "outside"}), encoding="utf-8")
    (state / "aaaa.json").write_text(
        json.dumps({"key": "real", "state": "done", "result": {"ok": True}}),
        encoding="utf-8",
    )
    (state / "zzzz.json").symlink_to(secret)  # newest mtime, but a symlink
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    mcp = _server(tmp_path)

    async def exercise() -> None:
        text = _text(await mcp.read_resource("gft://last-run"))
        data = json.loads(text)
        assert data["present"] is True
        assert data["record"]["key"] == "real"

    asyncio.run(exercise())

    # Only the symlink left: absence, not the secret's contents.
    (state / "aaaa.json").unlink()

    async def exercise_only_symlink() -> None:
        text = _text(await mcp.read_resource("gft://last-run"))
        assert json.loads(text) == {"present": False}

    asyncio.run(exercise_only_symlink())
