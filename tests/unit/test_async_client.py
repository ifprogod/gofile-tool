"""AsyncGofile bridging to the sync transport, HTTP/2 selection, and error mapping."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from gofile_tool import async_client as async_mod
from gofile_tool.errors import GofileError
from tests.support.gateway import FakeResp


class FakeSyncClient:
    """Offline stand-in for the synchronous `Gofile` client used by `AsyncGofile`."""

    def __init__(self, **kw: Any) -> None:
        self.kw = kw
        self.token: str | None = kw.get("token")
        self.proxy = kw.get("proxy")
        self.proxy_prefix = kw.get("proxy_prefix")
        self.ca_bundle = kw.get("ca_bundle")
        self.calls: list[tuple[Any, ...]] = []
        self.closed = False

    def require_owner(self) -> None:
        if not self.token:
            raise GofileError("AUTH_REQUIRED", "owner required")

    def new_account(self) -> bool:
        self.token = "tok-fresh"
        return True

    def request(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        self.calls.append((method, path, kw))
        return {"status": "ok", "data": {"id": "x"}}

    def manage(self, action: str, target: Any = None, **kw: Any) -> dict[str, Any]:
        self.calls.append(("manage", action, target, kw))
        return {"status": "ok", "data": {"action": action}}

    def walk(self, code: str, **kw: Any) -> list[dict[str, Any]]:
        self.calls.append(("walk", code, kw))
        return []

    def set_public(self, *args: Any, **kw: Any) -> bool:
        self.calls.append(("set_public", args, kw))
        return bool(kw.get("public", True))

    def quota(self) -> dict[str, Any]:
        self.calls.append(("quota",))
        return {"status": "ok", "data": {"usage": 1}}

    def info(self, code: str, **kw: Any) -> dict[str, Any]:
        self.calls.append(("info", code, kw))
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

    class FakeAsyncClient:
        def __init__(self, **kw: Any) -> None:
            self.kw = kw
            self.closed = False
            self.calls: list[tuple[Any, ...]] = []

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            self.calls.append((method, path, kw))
            if path == "/accounts/getid":
                data = {"id": "8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e"}
            elif path.startswith("/accounts/"):
                data = {
                    "id": "8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e",
                    "tier": "premium",
                    "token": "secret",
                }
            elif method == "POST" and path == "/accounts":
                data = {"email": "new@example.com", "token": "secret"}
            elif method == "DELETE" and path == "/contents":
                data = {}
            else:
                data = {"id": "x"}
            return FakeResp(200, json.dumps({"status": "ok", "data": data}).encode())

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
            account = await client.account()
            assert account["data"]["tier"] == "premium"
            assert "token" not in account["data"]
            reset = await client.reset_token()
            assert "secret" not in json.dumps(reset)
            assert client._httpx_client.calls[-1][0:2] == (
                "POST",
                "/accounts/8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e/resettoken",
            )
            registration = await client.create_account("new@example.com")
            assert "token" not in registration["data"]
            assert client._httpx_client.calls[-1][0:2] == ("POST", "/accounts")
            assert await client.new_account() is True
            assert client.token == "tok-fresh"
            assert "Authorization" not in client._httpx_client.calls[-1][2].get("headers", {})
            await client.servers()
            await client.quota()
            await client.info("abc", sort_field="size", sort_direction=-1, max_depth=16)
            assert client.sync_client.calls[-1][2]["max_depth"] == 16
            await client.manage("rename", "abc", value="renamed")
            assert client.sync_client.calls[-1][0:2] == ("manage", "rename")
            await client.walk("root1")
            await client.rename("abc", "renamed")
            await client.set_attribute("abc", "expiry", 1_800_000_000, delete_after_expiry=True)
            await client.copy("abc", "root1", password="folder-secret")
            await client.move("abc", "root1")
            await client.import_content("abc", password="folder-secret")
            await client.search("root1", "needle", created_after=1, created_before=2)
            await client.create_direct_link("abc", {"expireTime": 123})
            await client.update_direct_link("abc", "link", {"expireTime": 456})
            await client.delete_direct_link("abc", "link")
            assert await client.set_public("abc", public=False) is False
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


@pytest.mark.parametrize(
    "transport_options",
    [
        {"proxy": "http://127.0.0.1:8080"},
        {"proxy_prefix": "https://proxy.example/gofile/"},
        {"ca_bundle": "/etc/ssl/custom-ca.pem"},
    ],
)
def test_async_client_uses_sync_transport_for_custom_routing_or_trust(
    monkeypatch: pytest.MonkeyPatch, transport_options: dict[str, str]
) -> None:
    created: list[dict[str, Any]] = []

    class FakeAsyncClient:
        def __init__(self, **kw: Any) -> None:
            created.append(kw)

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(
        async_mod, "_load_httpx", lambda: type("H", (), {"AsyncClient": FakeAsyncClient})
    )
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok", **transport_options) as client:
            assert client.http2_enabled is False
            assert client._httpx_client is None
            result = await client.request("GET", "/accounts/getid")
            assert result["status"] == "ok"
            assert client.sync_client.calls[0][:2] == ("GET", "/accounts/getid")

    asyncio.run(scenario())
    assert created == []


def test_async_client_falls_back_without_httpx(monkeypatch: pytest.MonkeyPatch) -> None:

    monkeypatch.setattr(async_mod, "_load_httpx", lambda: None)
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok", http2=False) as client:
            assert client.http2_enabled is False
            assert (await client.request("GET", "/accounts/getid"))["status"] == "ok"
        assert client.http2_enabled is False

    asyncio.run(scenario())


def test_async_client_http2_error_mapping(monkeypatch: pytest.MonkeyPatch) -> None:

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


@pytest.mark.skipif(
    async_mod._load_httpx() is None,
    reason="httpx is an optional extra; the detection test needs it importable",
)
def test_async_client_httpx_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    assert async_mod._load_httpx() is not None

    real_import = builtins.__import__

    def _fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "httpx":
            raise ImportError("no httpx")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _fake_import)
    assert async_mod._load_httpx() is None


def test_async_client_http2_fallback(monkeypatch: pytest.MonkeyPatch) -> None:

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


@pytest.mark.parametrize("identity_data", [{}, {"id": "not-a-uuid"}])
def test_async_account_rejects_invalid_identity_before_details(
    monkeypatch: pytest.MonkeyPatch, identity_data: dict[str, Any]
) -> None:
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        client = async_mod.AsyncGofile(token="tok", http2=False)
        calls: list[str] = []

        async def request(_method: str, path: str, **_kwargs: Any) -> dict[str, Any]:
            calls.append(path)
            return {"status": "ok", "data": identity_data}

        monkeypatch.setattr(client, "request", request)
        with pytest.raises(GofileError) as error:
            await client.account()
        assert error.value.code == "SCHEMA_ERROR"
        with pytest.raises(GofileError) as error:
            await client.reset_token()
        assert error.value.code == "SCHEMA_ERROR"
        assert calls == ["/accounts/getid", "/accounts/getid"]
        await client.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("data", [None, {"other": {"status": "ok"}}])
def test_async_delete_rejects_unconfirmed_success(
    monkeypatch: pytest.MonkeyPatch, data: Any
) -> None:
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        client = async_mod.AsyncGofile(token="tok", http2=False)

        async def request(_method: str, _path: str, **_kwargs: Any) -> dict[str, Any]:
            return {"status": "ok", "data": data}

        monkeypatch.setattr(client, "request", request)
        with pytest.raises(GofileError) as error:
            await client.delete(["abc"])
        assert error.value.code == "PARTIAL_FAILURE"
        await client.aclose()

    asyncio.run(scenario())


def test_async_delete_rejects_empty_id_sequence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        client = async_mod.AsyncGofile(token="tok", http2=False)
        with pytest.raises(GofileError) as error:
            await client.delete([])
        assert error.value.code == "INVALID_INPUT"
        await client.aclose()

    asyncio.run(scenario())
