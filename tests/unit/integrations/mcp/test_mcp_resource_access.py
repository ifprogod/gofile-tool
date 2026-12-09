"""MCP resource reads: scope checks, semaphore sharing, admission errors, and ceilings.

Every read is scope-checked, shares the operation semaphore, and stays under the result
ceiling."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")

from mcp.server.mcpserver.exceptions import ResourceError  # noqa: E402

from gofile_tool.errors import GofileError  # noqa: E402
from gofile_tool.integrations.mcp import execution, server  # noqa: E402
from gofile_tool.integrations.mcp.scopes import ScopePolicy  # noqa: E402
from tests.support.mcp_server import PREVIEW, Client, make_server  # noqa: E402


def _read(mcp: Any, code: str = "fixture") -> Any:
    return mcp.read_resource(f"gofile://content/{code}")


def test_resource_read_requires_scope_and_redacts_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = ScopePolicy({"gofile:plan", "gofile:read", "gofile:resources"})
    mcp = make_server(tmp_path, allow_network=True, allow_resources=True, scope_policy=policy)
    monkeypatch.setattr(server.resources, "fetch_remote_slice", lambda *a, **k: PREVIEW)

    async def exercise() -> None:
        content = await _read(mcp)
        text = content[0].content if isinstance(content, tuple) else content
        assert "preview text" in str(text)

        # A policy narrowed after startup must still gate the read.
        policy.granted = frozenset({"gofile:plan", "gofile:read"})
        with pytest.raises(ResourceError, match="AUTH_REQUIRED"):
            await _read(mcp)
        policy.granted = frozenset({"gofile:plan", "gofile:read", "gofile:resources"})

        # Errors cross the protocol boundary as fixed text, never exception details.
        def denied(self: Any, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            raise GofileError("ACCESS_DENIED", "private detail")

        monkeypatch.setattr(Client, "walk", denied)
        with pytest.raises(ResourceError) as exc:
            await _read(mcp)
        assert str(exc.value).startswith("ACCESS_DENIED: ")
        assert "private detail" not in str(exc.value)

        def broken(self: Any, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            raise RuntimeError("private crash")

        monkeypatch.setattr(Client, "walk", broken)
        with pytest.raises(ResourceError, match="INTERNAL_ERROR") as exc2:
            await _read(mcp)
        assert "private crash" not in str(exc2.value)

    asyncio.run(exercise())


def test_resource_read_startup_scope_check(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="gofile_resources requires gofile:resources"):
        make_server(
            tmp_path,
            allow_network=True,
            allow_resources=True,
            scope_policy=ScopePolicy({"gofile:plan", "gofile:read"}),
        )
    with pytest.raises(GofileError, match="gofile_info requires gofile:read"):
        make_server(
            tmp_path,
            allow_network=True,
            allow_resources=True,
            scope_policy=ScopePolicy({"gofile:plan", "gofile:resources"}),
        )
    # Approval-gated scopes still fail fast at startup rather than per read.
    with pytest.raises(GofileError, match="requires a single-use approval token"):
        make_server(
            tmp_path,
            allow_network=True,
            allow_resources=True,
            scope_policy=ScopePolicy(
                {"gofile:plan", "gofile:read", "gofile:resources"},
                require_approval={"gofile:resources"},
            ),
        )


def test_resource_read_shares_the_operation_semaphore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server.resources, "fetch_remote_slice", lambda *a, **k: PREVIEW)
    entered = threading.Event()
    release = threading.Event()

    class SlowClient(Client):
        def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
            entered.set()
            release.wait(10)
            return super().info(code, **kwargs)

    mcp = make_server(
        tmp_path,
        allow_network=True,
        allow_resources=True,
        max_concurrent=1,
        client_factory=SlowClient,
    )

    async def exercise() -> None:
        tool = asyncio.create_task(mcp.call_tool("gofile_info", {"content": "fixture"}))
        assert await asyncio.to_thread(entered.wait, 10)
        with pytest.raises(ResourceError, match="BUSY"):
            await _read(mcp)
        release.set()
        assert (await tool).structured_content["ok"] is True
        content = await _read(mcp)
        assert "preview text" in str(content[0].content if isinstance(content, tuple) else content)

    asyncio.run(exercise())


def test_runner_read_admission_errors_and_cancellation() -> None:
    runner = execution.OperationRunner(max_concurrent=1)

    async def exercise() -> None:
        assert await runner.read(lambda cancel: "value") == "value"

        held = threading.Event()
        release = threading.Event()

        def blocking(cancel: threading.Event) -> str:
            held.set()
            release.wait(10)
            return "late"

        first = asyncio.create_task(runner.read(blocking))
        assert await asyncio.to_thread(held.wait, 10)
        with pytest.raises(ResourceError, match="BUSY"):
            await runner.read(lambda cancel: "other")
        release.set()
        assert await first == "late"

        seen: list[bool] = []
        finished = threading.Event()

        def cancellable(cancel: threading.Event) -> str:
            cancel.wait(10)
            seen.append(cancel.is_set())
            finished.set()
            return "cancelled"

        task = asyncio.create_task(runner.read(cancellable))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await asyncio.to_thread(finished.wait, 10)
        assert seen == [True]
        # The slot is released once the worker thread exits.
        assert await runner.read(lambda cancel: "after") == "after"

    asyncio.run(exercise())


def test_authorize_resource_helper() -> None:
    execution.authorize_resource(None)
    execution.authorize_resource(ScopePolicy({"gofile:resources"}))
    with pytest.raises(ResourceError, match="AUTH_REQUIRED"):
        execution.authorize_resource(ScopePolicy({"gofile:read"}))


def test_result_ceiling_never_recurses() -> None:
    tiny = execution.build_result({"a": 1}, max_bytes=0)
    assert tiny.is_error and tiny.structured_content["error"]["code"] == "RESULT_TOO_LARGE"
    assert execution.build_result("x" * 50, max_bytes=10).structured_content["error"]["code"] == (
        "RESULT_TOO_LARGE"
    )
    assert (
        execution.build_result(code="ACCESS_DENIED")
        .structured_content["error"]["message"]
        .startswith("Gofile denied access")
    )
    assert (
        "--max-file-bytes"
        in execution.build_result(code="INVALID_INPUT").structured_content["error"]["message"]
    )
