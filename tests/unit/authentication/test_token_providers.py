"""Token providers: QuickJS, auto fallback, pool file security, rotation, quota."""

import hashlib
import os
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import Gofile, GofileError
from gofile_tool.authentication.provider import AutoTokenProvider, build_token_provider
from gofile_tool.authentication.quickjs_provider import QuickJSTokenProvider


def test_quickjs_and_auto_token_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_script = "var wt = ''; function generateWT(data) { return 'qjs_wt_' + data.slice(0, 6); }"

    class FakeResp:
        status_code = 200
        headers = {"Content-Length": str(len(fake_script))}

        def __enter__(self) -> "FakeResp":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def iter_content(self, chunk_size: int = 65536):  # type: ignore[no-untyped-def]
            yield fake_script.encode("utf-8")

    monkeypatch.setattr("requests.Session.get", lambda self, url, **kw: FakeResp())
    provider = QuickJSTokenProvider()
    wt1 = provider.get("tok123456", timeout=5.0)
    assert wt1.startswith("qjs_wt_")
    assert provider.script_sha256 == hashlib.sha256(fake_script.encode()).hexdigest()
    # Cached hit
    assert provider.get("tok123456", timeout=5.0) == wt1
    provider.invalidate()

    auto = build_token_provider("auto")
    assert isinstance(auto, AutoTokenProvider)
    assert auto.get("tok999999", timeout=5.0).startswith("qjs_wt_")


def test_quickjs_window_offset_generates_and_caches_adjacent_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_script = "function generateWT(data) { return 'wt_' + Date.now(); }"

    class FakeResp:
        status_code = 200
        headers = {"Content-Length": str(len(fake_script))}

        def __enter__(self) -> "FakeResp":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def iter_content(self, chunk_size: int = 65536):  # type: ignore[no-untyped-def]
            yield fake_script.encode("utf-8")

    monkeypatch.setattr("requests.Session.get", lambda self, url, **kw: FakeResp())
    provider = QuickJSTokenProvider()
    current = provider.get("tok-window", timeout=5.0)
    previous = provider.get("tok-window", timeout=5.0, window_offset=-1)
    assert current != previous
    # The provider keeps one cached entry, so the offset token must stay cache-resident.
    assert provider.get("tok-window", timeout=5.0, window_offset=-1) == previous
    auto = AutoTokenProvider()
    auto_current = auto.get("tok-auto", timeout=5.0)
    auto_previous = auto.get("tok-auto", timeout=5.0, window_offset=-1)
    assert auto_current != auto_previous


def test_token_pool_file_security_rotation_and_pool_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gofile_tool.api.quota import compute_pool_quota
    from gofile_tool.authentication.token_pool import TokenPool, read_token_pool_file

    pool_file = tmp_path / "pool.tokens"
    pool_file.write_text("# primary + fallback\ntok_alpha\ntok_beta\ntok_alpha\n", encoding="utf-8")
    os.chmod(pool_file, 0o644)
    with pytest.raises(GofileError, match="permissions"):
        read_token_pool_file(pool_file)
    os.chmod(pool_file, 0o600)
    tokens = read_token_pool_file(pool_file)
    assert tokens == ["tok_alpha", "tok_beta"]

    pool = TokenPool(tokens)
    assert len(pool) == 2 and pool.current() == "tok_alpha"
    assert pool.rotate("tok_alpha") == "tok_beta"
    assert pool.rotate("tok_beta") == "tok_alpha"

    # Automatic rotation on HTTP 429 RATE_LIMIT in Transport.request
    seen_auth: list[str] = []
    calls = {"n": 0}

    class FakeResp429:
        def __init__(self, status: int, body: dict[str, Any]) -> None:
            self.status_code = status
            self.headers: dict[str, str] = {}
            self._body = body

        def __enter__(self) -> "FakeResp429":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def json(self) -> dict[str, Any]:
            return self._body

    class FakeSess:
        trust_env = True
        proxies: dict[str, str] = {}
        headers: dict[str, str] = {}

        def __enter__(self) -> "FakeSess":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def request(self, method: str, url: str, **kw: Any) -> FakeResp429:
            seen_auth.append(kw["headers"]["Authorization"])
            calls["n"] += 1
            if calls["n"] == 1:
                return FakeResp429(429, {"status": "error-rateLimit"})
            return FakeResp429(200, {"status": "ok", "data": {"id": "acc2"}})

    client = Gofile(token_pool=["tok_one", "tok_two"], auth_mode="api", retries=2)
    monkeypatch.setattr(client, "pause", lambda *a, **k: None)
    monkeypatch.setattr(client, "session", lambda: FakeSess())
    res = client.request("GET", "/accounts/website", website=False)
    assert res["data"]["id"] == "acc2"
    assert seen_auth == ["Bearer tok_one", "Bearer tok_two"]
    client.close()

    # Aggregated pool quota
    class DummyPoolClient:
        def __init__(self, tok: str) -> None:
            self.tok = tok

        def __enter__(self) -> "DummyPoolClient":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def manage(self, action: str) -> dict[str, Any]:
            amt = 1000 if self.tok == "tok_alpha" else 2500
            return {
                "status": "ok",
                "data": {
                    "id": f"id_{self.tok}",
                    "tier": "standard",
                    "rootFolder": f"root_{self.tok}",
                    "statsCurrent": {"storage": amt, "fileCount": 2, "folderCount": 1},
                    "ipTraffic": {"2026": {"12": {"2": amt * 10}}},
                },
            }

    agg = compute_pool_quota(DummyPoolClient, tokens, today=date(2026, 12, 2))
    assert agg["pool_size"] == 2
    assert agg["total_storage_bytes"] == 3500
    assert agg["total_ip_traffic_30d_bytes"] == 35000
