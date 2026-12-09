"""MCP download over-cap reporting, cancellation cleanup, and exhausted-server errors."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.api.transport import decode_response
from gofile_tool.errors import GofileError
from tests.support.http import Response
from tests.support.mcp_server import Client, make_server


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
        mcp = make_server(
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

    mcp = make_server(
        tmp_path, download_root=out, allow_network=True, client_factory=RecordingClient
    )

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
