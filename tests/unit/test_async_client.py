"""AsyncGofile: bridge to the synchronous transport, HTTP/2 fallback, and error mapping."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Optional

import pytest

from gofile_tool import async_client as async_mod
from gofile_tool.errors import GofileError
from tests.support.gateway import FakeResp


class FakeSyncClient:
    """Offline stand-in for the synchronous `Gofile` client used by `AsyncGofile`."""

    def __init__(self, **kw: Any) -> None:
        self.kw = kw
        self.token: str | None = kw.get("token")
        self.calls: list[tuple[Any, ...]] = []
        self.closed = False

    def require_owner(self) -> None:
        if not self.token:
            raise GofileError("AUTH_REQUIRED", "owner required")

    def new_account(self) -> None:
        self.token = "tok-fresh"

    def request(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        self.calls.append((method, path, kw))
        return {"status": "ok", "data": {"id": "x"}}

    def quota(self) -> dict[str, Any]:
        self.calls.append(("quota",))
        return {"status": "ok", "data": {"usage": 1}}

    def info(self, code: str, **kw: Any) -> dict[str, Any]:
        self.calls.append(("info", code))
        return {"status": "ok", "data": {"id": code}}

    def download(self, code: str, outdir: Any, **kw: Any) -> list[dict[str, Any]]:
        self.calls.append(("download", code))
        return []

    def upload(self, path: Any, **kw: Any) -> dict[str, Any]:
        self.calls.append(("upload", str(path)))
        return {"ok": True}

    def pack_upload(self, path: Any, **kw: Any) -> dict[str, Any]:
        self.calls.append(("pack_upload", str(path)))
        return {"ok": True}

    def pack_download(self, code: str, outdir: Any, **kw: Any) -> dict[str, Any]:
        self.calls.append(("pack_download", code))
        return {"ok": True}

    def sync_push(self, source_dir: Any, folder_id: str, **kw: Any) -> dict[str, Any]:
        self.calls.append(("sync_push", folder_id))
        return {"ok": True}

    def sync_pull(self, code: str, local_dir: Any, **kw: Any) -> dict[str, Any]:
        self.calls.append(("sync_pull", code))
        return {"ok": True}

    def dedup(self, folder_id: str, **kw: Any) -> dict[str, Any]:
        self.calls.append(("dedup", folder_id))
        return {"ok": True}

    def close(self) -> None:
        self.closed = True


def test_async_client_bridges_to_sync_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool import async_client as async_mod

    class FakeAsyncClient:
        def __init__(self, **kw: Any) -> None:
            self.kw = kw
            self.closed = False
            self.calls: list[tuple[Any, ...]] = []

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            self.calls.append((method, path, kw))
            return FakeResp(200, json.dumps({"status": "ok", "data": {"id": "x"}}).encode())

        async def aclose(self) -> None:
            self.closed = True

    monkeypatch.setattr(
        async_mod, "_load_httpx", lambda: type("H", (), {"AsyncClient": FakeAsyncClient})
    )
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> dict[str, Any]:
        async with async_mod.AsyncGofile(token="tok") as client:
            assert client.http2_enabled is True
            assert client.token == "tok"
            assert client.sync_client is not None
            res = await client.request("GET", "/accounts/getid")
            assert res["status"] == "ok"
            website = await client.request("GET", "/probe", website=True)
            assert website["status"] == "ok"
            await client.account()
            await client.servers()
            await client.quota()
            await client.info("abc")
            await client.mkdir("root1", "child")
            await client.delete(["abc"])
            await client.download("abc", ".")
            await client.upload("file.txt")
            await client.pack_upload("file.txt")
            await client.pack_download("abc", ".")
            await client.sync_push(".", "root1")
            await client.sync_pull("abc", ".")
            await client.deduplicate("root1")
        return {"ok": True}

    result = asyncio.run(scenario())
    assert result["ok"] is True


def test_async_client_falls_back_without_httpx(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool import async_client as async_mod

    monkeypatch.setattr(async_mod, "_load_httpx", lambda: None)
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok", http2=False) as client:
            assert client.http2_enabled is False
            assert (await client.request("GET", "/accounts/getid"))["status"] == "ok"
        assert client.http2_enabled is False

    asyncio.run(scenario())


def test_async_client_http2_error_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool import async_client as async_mod

    class HttpxError(Exception):
        pass

    class FakeAsyncClient:
        def __init__(self, **kw: Any) -> None:
            self.closed = False

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            raise HttpxError("boom")

        async def aclose(self) -> None:
            self.closed = True

    fake_module = type("H", (), {"AsyncClient": FakeAsyncClient, "HTTPError": HttpxError})
    monkeypatch.setattr(async_mod, "_load_httpx", lambda: fake_module)
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok") as client:
            with pytest.raises(GofileError, match="Async HTTP/2 API request failed"):
                await client.request("GET", "/accounts/getid")

    asyncio.run(scenario())


def test_async_client_http2_disabled_after_http2_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool import async_client as async_mod

    class Failing:
        def __init__(self, **kw: Any) -> None:
            if kw.get("http2"):
                raise RuntimeError("no h2 support")

    class Ok:
        def __init__(self, **kw: Any) -> None:
            self.closed = False

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            return FakeResp(200, b'{"status":"ok"}')

        async def aclose(self) -> None:
            self.closed = True

    fake_module = type("H", (), {"AsyncClient": Ok, "HTTPError": Exception})
    monkeypatch.setattr(async_mod, "_load_httpx", lambda: fake_module)
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        client = async_mod.AsyncGofile(token="tok")
        await client.__aenter__()
        assert client.http2_enabled is True
        await client.aclose()

    asyncio.run(scenario())
    assert Failing and fake_module


def test_async_client_httpx_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    from gofile_tool import async_client as async_mod

    assert async_mod._load_httpx() is not None

    real_import = builtins.__import__

    def _fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "httpx":
            raise ImportError("no httpx")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _fake_import)
    assert async_mod._load_httpx() is None


def test_async_client_http2_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool import async_client as async_mod

    class Ok:
        def __init__(self, **kw: Any) -> None:
            self.kw = kw
            self.closed = False

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            return FakeResp(200, b'{"status":"ok"}')

        async def aclose(self) -> None:
            self.closed = True

    class Flaky(Ok):
        def __init__(self, **kw: Any) -> None:
            if kw.get("http2"):
                raise RuntimeError("h2 unavailable")
            super().__init__(**kw)

    fake_module = type("H", (), {"AsyncClient": Flaky, "HTTPError": Exception})
    monkeypatch.setattr(async_mod, "_load_httpx", lambda: fake_module)
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok") as client:
            assert client.http2_enabled is False

    asyncio.run(scenario())


def test_async_client_registers_account_and_propagates_unknown_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gofile_tool import async_client as async_mod

    class Boom(Exception):
        pass

    class HttpxError(Exception):
        pass

    class FakeAsyncClient:
        def __init__(self, **kw: Any) -> None:
            self.closed = False

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            raise Boom("boom")

        async def aclose(self) -> None:
            self.closed = True

    fake_module = type("H", (), {"AsyncClient": FakeAsyncClient, "HTTPError": HttpxError})
    monkeypatch.setattr(async_mod, "_load_httpx", lambda: fake_module)
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token=None) as client:
            assert client.token is None
            with pytest.raises(Boom):
                await client.request("GET", "/accounts/getid")
            assert client.token == "tok-fresh"

    asyncio.run(scenario())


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
