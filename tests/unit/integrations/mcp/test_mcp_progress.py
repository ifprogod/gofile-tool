"""MCP progress notifications (issue #87): opt-in, milestone-accurate, schema-neutral."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

pytest.importorskip("mcp")

from gofile_tool import telemetry  # noqa: E402
from gofile_tool.integrations.mcp import launcher, server  # noqa: E402
from gofile_tool.integrations.mcp.server.progress import (  # noqa: E402
    TransferProgress,
    run_with_transfer_progress,
)


class FakeSession:
    """Fake progress session: records every report instead of touching the wire."""

    def __init__(self) -> None:
        self.calls: list[tuple[float, float | None, str | None]] = []

    async def report_progress(
        self, progress: float, total: float | None = None, message: str | None = None
    ) -> None:
        self.calls.append((progress, total, message))


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_run_without_flag_or_context_is_plain() -> None:
    session = FakeSession()
    seen: list[str] = []

    async def run() -> str:
        seen.append("ran")
        return "ok"

    # Progress disabled: no notifications, result untouched.
    assert _run(run_with_transfer_progress(session, False, "download", run)) == "ok"
    # Enabled but no request context (e.g. a direct call): same plain path.
    assert _run(run_with_transfer_progress(None, True, "download", run)) == "ok"
    assert seen == ["ran", "ran"]
    assert session.calls == []


def test_start_milestone_completion_sequence() -> None:
    session = FakeSession()
    state: dict[str, Any] = {"op": "download", "total": 1000, "live": 0}
    emitter = TransferProgress(session.report_progress, op="download", state=lambda: dict(state))

    async def scenario() -> None:
        await emitter.start()
        state["live"] = 150
        await emitter.tick()
        state["live"] = 400
        await emitter.tick()
        state["live"] = 1000
        await emitter.tick()
        # The session ends before finish: totals adopted earlier still describe completion.
        state.update(op=None, total=0, live=0)
        await emitter.finish()

    _run(scenario())
    assert session.calls == [
        (0, 1000, "download start"),
        (150, 1000, "download 10%"),
        (400, 1000, "download 40%"),
        (1000, 1000, "download 100%"),
        (1000, 1000, "download complete"),
    ]


def test_total_adopted_late_after_walk_plans_the_transfer() -> None:
    """The download session starts after planning: early ticks wait for the total."""
    session = FakeSession()
    state: dict[str, Any] = {"op": None, "total": 0, "live": 0}
    emitter = TransferProgress(session.report_progress, op="download", state=lambda: dict(state))

    async def scenario() -> None:
        await emitter.start()
        await emitter.tick()  # still unplanned: no milestone
        state.update(op="download", total=500, live=0)
        await emitter.tick()  # adopted, but no bytes yet
        state["live"] = 50
        await emitter.tick()
        await emitter.finish()

    _run(scenario())
    assert session.calls == [
        (0, None, "download start"),
        (50, 500, "download 10%"),
        (500, 500, "download complete"),
    ]


def test_foreign_session_emits_start_and_completion_only() -> None:
    """A different operation owns telemetry: never misreport its bytes as ours."""
    session = FakeSession()
    state: dict[str, Any] = {"op": "upload", "total": 900, "live": 450}
    emitter = TransferProgress(session.report_progress, op="download", state=lambda: dict(state))

    async def scenario() -> None:
        await emitter.start()
        await emitter.tick()
        await emitter.finish()

    _run(scenario())
    assert session.calls == [
        (0, None, "download start"),
        (0, None, "download complete"),
    ]


def test_pump_polls_until_cancelled() -> None:
    session = FakeSession()
    state: dict[str, Any] = {"op": "upload", "total": 100, "live": 0}
    emitter = TransferProgress(
        session.report_progress, op="upload", state=lambda: dict(state), interval=0.01
    )

    async def scenario() -> None:
        await emitter.start()
        task = asyncio.create_task(emitter.pump())
        state["live"] = 60
        await asyncio.sleep(0.03)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await emitter.finish()

    _run(scenario())
    messages = [call[2] for call in session.calls]
    assert messages[0] == "upload start"
    assert "upload 60%" in messages
    assert messages[-1] == "upload complete"


def test_run_with_progress_completes_even_when_the_transfer_fails() -> None:
    session = FakeSession()

    async def scenario() -> None:
        async def failing() -> str:
            raise RuntimeError("transfer exploded")

        with pytest.raises(RuntimeError, match="transfer exploded"):
            await run_with_transfer_progress(
                session,
                True,
                "download",
                lambda: failing(),
            )

    _run(scenario())
    # Idle telemetry: no totals to adopt, but start and completion still bracket the failure.
    assert session.calls[0] == (0, None, "download start")
    assert session.calls[-1] == (0, None, "download complete")


def test_progress_flag_keeps_tool_input_schemas_identical(tmp_path) -> None:
    """Opt-in notifications must not change GofileToolMCPResultV1 or any input schema."""

    async def scenario() -> None:
        grants = {"download_root": tmp_path, "allow_network": True, "token": "SECRET"}
        plain = await server.create_server(tmp_path, **grants).list_tools()  # type: ignore[arg-type]
        opted = await server.create_server(tmp_path, progress=True, **grants).list_tools()  # type: ignore[arg-type]
        assert {tool.name: tool.input_schema for tool in plain} == {
            tool.name: tool.input_schema for tool in opted
        }
        download = next(tool for tool in opted if tool.name == "gofile_download")
        assert "context" not in download.input_schema.get("properties", {})

    _run(scenario())


def test_live_progress_accessor_roundtrip() -> None:
    assert telemetry.live_progress() == {"op": None, "total": 0, "live": 0}
    telemetry.begin_session("download", 100)
    try:
        telemetry.note_chunk(30)
        assert telemetry.live_progress() == {"op": "download", "total": 100, "live": 30}
    finally:
        telemetry.end_session()
    assert telemetry.live_progress() == {"op": None, "total": 0, "live": 0}


def test_launcher_forwards_the_progress_flag(
    tmp_path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    captured: dict[str, Any] = {}

    class Fake:
        def run(self, *, transport: str, **kwargs: Any) -> None:
            captured["transport"] = transport

    monkeypatch.setattr(server, "create_server", lambda *a, **kw: captured.update(kw) or Fake())
    monkeypatch.delenv("GFT_MCP_HTTP_TOKEN", raising=False)
    root = tmp_path / "read"
    root.mkdir()
    base = ["--read-root", str(root)]

    assert launcher.main(base) == 0
    assert captured["progress"] is False
    assert launcher.main([*base, "--progress"]) == 0
    assert captured["progress"] is True
    assert capsys.readouterr().err == ""
