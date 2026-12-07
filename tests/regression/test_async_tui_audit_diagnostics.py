"""N-10 audit round: async HTTP/2 retries, TUI resilience, audit log, diagnostics, MCP policy."""

from __future__ import annotations

import asyncio
import json
import os
import stat
from pathlib import Path
from typing import Any, Optional

import pytest

from gofile_tool import async_client as async_mod
from gofile_tool.cli import tui
from gofile_tool.controlplane import AuditLog
from gofile_tool.diagnostics import export_report
from gofile_tool.errors import GofileError
from gofile_tool.integrations.mcp.server import create_server

# --------------------------------------------------------------------------------------
# async_client.py
# --------------------------------------------------------------------------------------


class _Sync:
    """Stand-in for the synchronous client, including its retry policy knobs."""

    def __init__(self, **kw: Any) -> None:
        self.token = kw.get("token")
        self.retries = kw.get("retries", 0)
        self.deadline = kw.get("deadline", 600.0)
        self.paused: list[tuple[int, float, Optional[str]]] = []

    def pause(self, attempt: int, end: float, retry_after: Optional[str]) -> None:
        self.paused.append((attempt, end, retry_after))

    def new_account(self) -> None:
        self.token = "tok-fresh"

    def require_owner(self) -> None:
        return None

    def close(self) -> None:
        return None


class _NoPause(_Sync):
    pause = None  # type: ignore[assignment]


class _Response:
    def __init__(self, status: int, body: bytes, headers: Optional[dict[str, str]] = None) -> None:
        self.status_code = status
        self._body = body
        self.headers = headers or {}

    def json(self) -> Any:
        return json.loads(self._body.decode("utf-8"))


class _HttpxError(Exception):
    pass


def _install(
    monkeypatch: pytest.MonkeyPatch,
    script: dict[str, list[Any]],
    sync_cls: type = _Sync,
) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    class _Async:
        def __init__(self, **kw: Any) -> None:
            self.kw = kw

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            calls.append((method, path))
            seen = sum(1 for called, _ in calls if called == method)
            steps = script[method]
            item = steps[min(seen - 1, len(steps) - 1)]
            if isinstance(item, Exception):
                raise item
            return item

        async def aclose(self) -> None:
            return None

    module = type("H", (), {"AsyncClient": _Async, "HTTPError": _HttpxError})
    monkeypatch.setattr(async_mod, "_load_httpx", lambda: module)
    monkeypatch.setattr(async_mod, "Gofile", sync_cls)
    return calls


_OK = _Response(200, b'{"status":"ok","data":{"id":"x"}}')
_THROTTLED = _Response(429, b"{}", {"Retry-After": "3"})
_UNAVAILABLE = _Response(503, b"{}")


def test_async_http2_retries_replayable_get(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install(monkeypatch, {"GET": [_THROTTLED, _OK]})

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok", retries=2) as client:
            sync = client.sync_client
            assert await client.request("GET", "/accounts/getid") == {
                "status": "ok",
                "data": {"id": "x"},
            }
            assert calls == [("GET", "/accounts/getid")] * 2
            assert len(sync.paused) == 1
            attempt, end, retry_after = sync.paused[0]
            assert attempt == 0 and retry_after == "3" and end > 0

    asyncio.run(scenario())


def test_async_http2_never_replays_mutations(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install(monkeypatch, {"POST": [_THROTTLED]})

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok", retries=2) as client:
            with pytest.raises(GofileError) as throttled:
                await client.request("POST", "/contents/move", json_body={"a": 1})
            assert throttled.value.code == "RATE_LIMIT" and throttled.value.retryable is True
            assert client.sync_client.paused == []
            assert calls == [("POST", "/contents/move")]

    asyncio.run(scenario())


def test_async_http2_exhausts_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install(monkeypatch, {"GET": [_UNAVAILABLE]})

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok", retries=2) as client:
            with pytest.raises(GofileError) as failed:
                await client.request("GET", "/servers")
            assert failed.value.code == "NETWORK_ERROR" and failed.value.retryable is True
            assert [pause[0] for pause in client.sync_client.paused] == [0, 1]
            assert len(calls) == 3

    asyncio.run(scenario())


def test_async_http2_budget_and_transport_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install(monkeypatch, {"GET": [_HttpxError("reset"), _OK]})

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok", retries=1) as client:
            sync = client.sync_client
            result = await client.request("GET", "/accounts/getid")
            assert result["data"]["id"] == "x"
            assert len(sync.paused) == 1 and sync.paused[0][2] is None
            assert len(calls) == 2

    asyncio.run(scenario())

    # No retry budget: one attempt, no backoff.
    calls = _install(monkeypatch, {"GET": [_UNAVAILABLE]})

    async def no_budget() -> None:
        async with async_mod.AsyncGofile(token="tok", retries=0) as client:
            with pytest.raises(GofileError) as failed:
                await client.request("GET", "/accounts/getid")
            assert failed.value.code == "NETWORK_ERROR" and failed.value.retryable is True
            assert client.sync_client.paused == [] and len(calls) == 1

    asyncio.run(no_budget())

    # A client without a backoff helper never retries either.
    calls = _install(monkeypatch, {"GET": [_THROTTLED]}, sync_cls=_NoPause)

    async def no_pause() -> None:
        async with async_mod.AsyncGofile(token="tok", retries=3) as client:
            with pytest.raises(GofileError) as throttled:
                await client.request("GET", "/accounts/getid")
            assert throttled.value.code == "RATE_LIMIT" and len(calls) == 1

    asyncio.run(no_pause())


# --------------------------------------------------------------------------------------
# cli/tui.py
# --------------------------------------------------------------------------------------


class _NoToken:
    token = None


class _Remote:
    token = "t"

    def __init__(self, data: Any) -> None:
        self.data = data
        self.warnings: list[str] = []

    def manage(self, action: str) -> dict[str, Any]:
        return {"data": {"rootFolder": "rootid", "statsCurrent": {"storage": 5}, "ipTraffic": {}}}

    def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return {"data": self.data, "metadata": {"hasNextPage": False}}


def test_tui_rejects_invalid_max_items(tmp_path: Path) -> None:
    for bad in (0, -1, True, 1.5, "5"):
        with pytest.raises(GofileError) as caught:
            tui.collect_tui_snapshot(_NoToken(), local_dir=tmp_path, max_items=bad)
        assert caught.value.code == "INVALID_INPUT"


def test_tui_local_pane_lists_links_without_following_them(tmp_path: Path) -> None:
    (tmp_path / "dir").mkdir()
    (tmp_path / "file.txt").write_bytes(b"0123456789")
    (tmp_path / "link-to-file").symlink_to(tmp_path / "file.txt")
    (tmp_path / "link-to-dir").symlink_to(tmp_path / "dir", target_is_directory=True)
    (tmp_path / "dangling").symlink_to(tmp_path / "missing")
    os.mkfifo(tmp_path / "fifo")

    snap = tui.collect_tui_snapshot(_NoToken(), local_dir=tmp_path)
    assert snap["local_entries"] == [
        {"name": "dir/", "type": "dir", "size": 0},
        {"name": "dangling", "type": "file", "size": 0},
        {"name": "fifo", "type": "file", "size": 0},
        {"name": "file.txt", "type": "file", "size": 10},
        {"name": "link-to-dir", "type": "file", "size": 0},
        {"name": "link-to-file", "type": "file", "size": 0},
    ]
    limited = tui.collect_tui_snapshot(_NoToken(), local_dir=tmp_path, max_items=1)
    assert [entry["name"] for entry in limited["local_entries"]] == ["dir/"]
    missing = tui.collect_tui_snapshot(_NoToken(), local_dir=tmp_path / "missing")
    assert missing["local_entries"] == [] and missing["quota"] is None


def test_tui_local_pane_skips_vanished_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.txt").write_bytes(b"a")
    (tmp_path / "b.txt").write_bytes(b"bb")
    real_lstat = Path.lstat

    def flaky(self: Path, *args: Any, **kwargs: Any) -> os.stat_result:
        if self.name == "b.txt":
            raise FileNotFoundError(2, "vanished", str(self))
        return real_lstat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", flaky)
    snap = tui.collect_tui_snapshot(_NoToken(), local_dir=tmp_path)
    assert [entry["name"] for entry in snap["local_entries"]] == ["a.txt"]


def test_tui_remote_pane_tolerates_malformed_children(tmp_path: Path) -> None:
    text = _Remote({"name": "root", "children": "not-a-mapping"})
    snap = tui.collect_tui_snapshot(text, local_dir=tmp_path, remote_target="root")
    assert snap["remote_entries"] == [] and snap["remote_name"] == "root"
    assert snap["quota"]["storage_bytes"] == 5
    assert snap["quota"]["ip_traffic_30d_bytes"] == 0

    mixed = _Remote(
        {
            "name": "root",
            "children": [
                "junk",
                {"id": "f1", "name": "a.bin", "type": "file", "size": "12"},
                {"id": "f2", "name": "b.bin", "type": "file", "size": True},
                {"id": "d1", "name": "sub", "type": "folder", "size": -3},
            ],
        }
    )
    snap = tui.collect_tui_snapshot(mixed, local_dir=tmp_path, remote_target="root")
    assert [(e["name"], e["type"], e["size"]) for e in snap["remote_entries"]] == [
        ("a.bin", "file", 0),
        ("b.bin", "file", 0),
        ("sub/", "folder", 0),
    ]

    mapping = _Remote({"children": {"k": {"id": "f3", "name": "c.bin", "type": "file", "size": 7}}})
    snap = tui.collect_tui_snapshot(mapping, local_dir=tmp_path, remote_target="root")
    assert snap["remote_name"] == "root"
    assert [entry["size"] for entry in snap["remote_entries"]] == [7]

    scalar = _Remote("not-an-object")
    snap = tui.collect_tui_snapshot(scalar, local_dir=tmp_path, remote_target="root")
    assert snap["remote_entries"] == [] and snap["remote_name"] == "root"


def test_tui_loop_survives_snapshot_and_command_errors(tmp_path: Path) -> None:
    class Flaky:
        token = None

        def __init__(self) -> None:
            self.calls = 0

        def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
            self.calls += 1
            if self.calls == 1:
                raise GofileError("ACCESS_DENIED", "folder is private")
            if self.calls == 2:
                raise OSError("connection reset")
            return {"data": {"name": "root", "children": {}}}

    outputs: list[str] = []
    answers = iter(["ls ../escape", "ls ok", "q"])
    result = tui.run_interactive_tui(
        Flaky(),
        local_dir=tmp_path,
        remote_target="root",
        input_fn=lambda prompt: next(answers),
        output_fn=outputs.append,
    )
    assert result == {"ok": True, "steps": 3, "final_target": "ok"}
    assert outputs[0] == "gft-tui: folder is private"
    assert outputs[1] == "gft-tui: Invalid content code"
    assert outputs[2] == "gft-tui: connection reset"
    assert "Local" in outputs[3] and "Remote" in outputs[3]


# --------------------------------------------------------------------------------------
# controlplane/__init__.py
# --------------------------------------------------------------------------------------


def test_audit_log_rejects_wrong_shapes(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    for bad in ("[1, 2]", '{"ts": 1, "hash": 5}', '"text"', "null", "{not json"):
        path.write_text('{"hash": "h"}\n' + bad + "\n")
        with pytest.raises(GofileError) as caught:
            AuditLog(path)
        assert caught.value.code == "SCHEMA_ERROR"
        assert "line 2" in str(caught.value)
    path.write_text('{"hash": "h"}\n\n')
    assert [record["hash"] for record in AuditLog(path).tail(5)] == ["h"]


def test_audit_append_rejects_non_serializable_details(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    record = log.append("alice", "run", count=1)
    assert record["hash"] and path.read_text().count("\n") == 1

    cyclic: dict[str, Any] = {}
    cyclic["self"] = cyclic
    for bad in (object(), cyclic):
        with pytest.raises(GofileError) as caught:
            log.append("alice", "run", payload=bad)
        assert caught.value.code == "INVALID_INPUT"
    # Nothing partial was written and the chain still verifies.
    assert path.read_text().count("\n") == 1
    assert log.verify()["ok"] is True and log.verify()["records"] == 1
    assert [entry["actor"] for entry in log.tail(10)] == ["alice"]


# --------------------------------------------------------------------------------------
# diagnostics.py
# --------------------------------------------------------------------------------------


def test_export_report_relative_name_lands_in_output_directory(tmp_path: Path) -> None:
    out = tmp_path / "exports"
    report = export_report("report.json", output=str(out))
    written = out / "report.json"
    assert written.is_file()
    assert stat.S_IMODE(written.stat().st_mode) & 0o077 == 0
    saved = json.loads(written.read_text())
    assert saved["advisory"] is True and saved["telemetry"] is False
    assert report["advisory"] is True and report["network_access"] is False
    with pytest.raises(FileExistsError):
        export_report("report.json", output=str(out))
    # An absolute name ignores `output`.
    absolute = tmp_path / "abs.json"
    export_report(str(absolute), output=str(out))
    assert absolute.is_file()


# --------------------------------------------------------------------------------------
# integrations/mcp/server.py
# --------------------------------------------------------------------------------------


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
