"""Regression tests for the MCP audit findings (S-04, I-05, I-07, I-08, R-06)."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("mcp")

from mcp.server.mcpserver.exceptions import ResourceError  # noqa: E402

from gofile_tool.api.transport import decode_response  # noqa: E402
from gofile_tool.errors import GofileError  # noqa: E402
from gofile_tool.integrations.mcp import execution, launcher, server  # noqa: E402
from gofile_tool.integrations.mcp.scopes import ScopePolicy  # noqa: E402
from tests.support.http import Response  # noqa: E402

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


def _server(tmp_path: Path, **kwargs: Any) -> Any:
    kwargs.setdefault("client_factory", Client)
    kwargs.setdefault("token", "tok")
    return server.create_server(tmp_path, **kwargs)


def _read(mcp: Any, code: str = "fixture") -> Any:
    return mcp.read_resource(f"gofile://content/{code}")


def test_resource_read_requires_scope_and_redacts_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = ScopePolicy({"gofile:plan", "gofile:read", "gofile:resources"})
    mcp = _server(tmp_path, allow_network=True, allow_resources=True, scope_policy=policy)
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
        _server(
            tmp_path,
            allow_network=True,
            allow_resources=True,
            scope_policy=ScopePolicy({"gofile:plan", "gofile:read"}),
        )
    with pytest.raises(GofileError, match="gofile_info requires gofile:read"):
        _server(
            tmp_path,
            allow_network=True,
            allow_resources=True,
            scope_policy=ScopePolicy({"gofile:plan", "gofile:resources"}),
        )
    # Approval-gated scopes still fail fast at startup rather than per read.
    with pytest.raises(GofileError, match="requires a single-use approval token"):
        _server(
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

    mcp = _server(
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


@pytest.mark.parametrize(
    ("flag", "value"),
    [
        ("--max-plan-files", "0"),
        ("--max-plan-files", "10000001"),
        ("--download-workers", "0"),
        ("--download-workers", "1025"),
        ("--download-segments", "0"),
        ("--download-segments", "129"),
        ("--request-timeout", "0"),
        ("--operation-deadline", "0"),
        ("--retries", "-1"),
        ("--retries", "101"),
        ("--max-concurrent", "0"),
        ("--max-result-bytes", "512"),
    ],
)
def test_launcher_rejects_out_of_range_numbers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], flag: str, value: str
) -> None:
    assert launcher.main(["--read-root", str(tmp_path), f"{flag}={value}"]) == 2
    assert flag in capsys.readouterr().err


def test_launcher_bounds_reject_negative_sizes_and_rates(tmp_path: Path) -> None:
    base = dict(
        max_plan_files=1000,
        max_file_bytes=1024,
        download_workers=2,
        download_segments=1,
        download_rate=1024.0,
        request_timeout=10.0,
        operation_deadline=60.0,
        retries=0,
        max_concurrent=1,
        max_result_bytes=128 * 1024,
    )
    assert launcher._bounds_error(SimpleNamespace(**base)) is None
    for field in ("max_file_bytes", "download_rate"):
        bad = dict(base, **{field: -1})
        assert field.replace("_", "-") in launcher._bounds_error(SimpleNamespace(**bad))
    # argparse itself already rejects negative byte sizes and rates before this check.
    for flag in ("--max-file-bytes=-1", "--download-rate=-1"):
        with pytest.raises(SystemExit) as exc:
            launcher.main(["--read-root", str(tmp_path), flag])
        assert exc.value.code == 2


def test_launcher_reports_missing_scope_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GOFILE_TOKEN", "tok")
    rc = launcher.main(
        [
            "--read-root",
            str(tmp_path),
            "--allow-network",
            "--allow-resources",
            "--scope",
            "gofile:plan",
            "--scope",
            "gofile:resources",
        ]
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert "gofile_info requires gofile:read" in err
    assert "gofile_resources requires gofile:resources" not in err


def test_download_over_cap_is_not_reported_as_success(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()

    class OversizeClient(Client):
        def download(self, code: str, destination: Any, **kwargs: Any) -> list[dict[str, Any]]:
            self.download_kwargs = kwargs
            return []

        def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            return [{"id": "big", "name": "big.bin", "size": 70 * 1024 * 1024, "md5": "1" * 32}]

    class EmptyClient(OversizeClient):
        def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            return []

    async def exercise(client: type[Client], expected: str) -> None:
        mcp = _server(
            tmp_path,
            download_root=out,
            allow_network=True,
            max_file_bytes=64 * 1024 * 1024,
            client_factory=client,
        )
        res = await mcp.call_tool("gofile_download", {"content": "fixture"})
        body = res.structured_content
        assert body["ok"] is (expected == "empty")
        if expected == "empty":
            assert body["data"]["completed"] == 0 and body["data"]["empty"] is True
        else:
            assert body["error"]["code"] == expected
            assert "--max-file-bytes" in body["error"]["message"]

    asyncio.run(exercise(OversizeClient, "INVALID_INPUT"))
    asyncio.run(exercise(EmptyClient, "empty"))


def test_download_requests_partial_cleanup_on_cancel(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    seen: dict[str, Any] = {}

    class RecordingClient(Client):
        def download(self, code: str, destination: Any, **kwargs: Any) -> list[dict[str, Any]]:
            seen.update(kwargs)
            return [{"ok": True}]

    mcp = _server(tmp_path, download_root=out, allow_network=True, client_factory=RecordingClient)

    async def exercise() -> None:
        res = await mcp.call_tool("gofile_download", {"content": "fixture"})
        assert res.structured_content["data"]["completed"] == 1

    asyncio.run(exercise())
    assert seen["discard_on_cancel"] is True


def test_cancelled_download_discards_partials_only_when_requested(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, g: Any, metadata: dict[str, Any]
) -> None:
    from tests.support.http import network

    class Cancelling(Response):
        def iter_content(self, size: int) -> Any:
            yield b"a"
            g.cancel_event.set()
            yield b"b"

    g.cancel_event = threading.Event()
    network(monkeypatch, g, [Cancelling()])
    kept = g._get_one(metadata, tmp_path / "keep", discard_on_cancel=False)
    assert kept["error"]["code"] == "CANCELLED"
    assert (tmp_path / "keep" / "test.bin.part").exists()
    assert (tmp_path / "keep" / "test.bin.part.json").exists()

    g.cancel_event = threading.Event()
    network(monkeypatch, g, [Cancelling()])
    dropped = g._get_one(metadata, tmp_path / "drop", discard_on_cancel=True)
    assert dropped["error"]["code"] == "CANCELLED"
    assert not (tmp_path / "drop" / "test.bin.part").exists()
    assert not (tmp_path / "drop" / "test.bin.part.json").exists()
    assert not (tmp_path / "drop" / "test.bin").exists()


def test_cancelled_download_cleanup_survives_filesystem_fault(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, g: Any, metadata: dict[str, Any]
) -> None:
    from gofile_tool.filesystem.store import SafeStore
    from tests.support.http import network

    class Cancelling(Response):
        def iter_content(self, size: int) -> Any:
            yield b"a"
            g.cancel_event.set()
            yield b"b"

    def fail_remove(self: Any, suffix: str) -> None:
        raise OSError("injected")

    g.cancel_event = threading.Event()
    network(monkeypatch, g, [Cancelling()])
    monkeypatch.setattr(SafeStore, "remove", fail_remove)
    result = g._get_one(metadata, tmp_path, discard_on_cancel=True)
    assert result["error"]["code"] == "CANCELLED"


def test_exhausted_server_errors_are_network_errors() -> None:
    # I-07: a 5xx whose body is not a rate-limit envelope must not be reported as RATE_LIMIT.
    for status in (500, 502, 503):
        with pytest.raises(GofileError) as exc:
            decode_response(Response(status=status, payload={"status": "error-server"}))
        assert exc.value.code == "NETWORK_ERROR" and exc.value.retryable is True
        with pytest.raises(GofileError) as exc_non_json:
            decode_response(Response(status=status))
        assert exc_non_json.value.code == "NETWORK_ERROR"
    with pytest.raises(GofileError) as exc_rate:
        decode_response(Response(status=500, payload={"status": "error-rateLimit"}))
    assert exc_rate.value.code == "RATE_LIMIT" and exc_rate.value.retryable is True
