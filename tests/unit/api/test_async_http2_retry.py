"""AsyncGofile HTTP/2 retry budget and replay policy."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Optional

import pytest

from gofile_tool import async_client as async_mod
from gofile_tool.errors import GofileError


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
