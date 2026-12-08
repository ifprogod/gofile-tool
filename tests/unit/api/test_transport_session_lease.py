"""Transport: session lease, rate limit, and website rotation."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

import gofile_tool.api.transport as transport_mod
from gofile_tool import Gofile, TokenPool


def test_transport_session_lease_and_rate_limit_website_rotation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = TokenPool(["tokA", "tokB"])
    with Gofile(token_pool=pool, auth_mode="auto", retries=1) as client:
        lease = client.session()
        assert "User-Agent" in lease.headers
        assert lease.__exit__() is None

    # Proxy path + monkeypatched Session branch:
    class DummySession:
        def __init__(self) -> None:
            self.trust_env = True
            self.proxies: dict[str, str] = {}
            self.headers: dict[str, str] = {}
            self.calls = 0

        def __enter__(self) -> DummySession:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def request(self, *_: Any, **kwargs: Any) -> Any:
            class _Resp:
                def __init__(
                    self, status_code: int, headers: dict[str, str], payload: dict[str, Any]
                ) -> None:
                    self.status_code = status_code
                    self.headers = headers
                    self._payload = payload

                def __enter__(self) -> _Resp:
                    return self

                def __exit__(self, *_: object) -> None:
                    return None

                def json(self) -> dict[str, Any]:
                    return self._payload

            self.calls += 1
            hdrs = kwargs.get("headers") or {}
            if self.calls == 1:
                return _Resp(429, {"Retry-After": "0"}, {"status": "error-rateLimit"})
            assert hdrs["Authorization"] == "Bearer tokB"
            assert hdrs["X-Website-Token"] == "wt-tokB"
            return _Resp(200, {}, {"status": "ok", "data": {"ok": 1}})

    dummy = DummySession()
    monkeypatch.setattr(transport_mod.requests, "Session", lambda: dummy)
    c2 = Gofile(token_pool=TokenPool(["tokA", "tokB"]), proxy="http://127.0.0.1:8080", retries=1)
    monkeypatch.setattr(c2, "provider", SimpleNamespace(get=lambda tok, timeout=45: f"wt-{tok}"))
    monkeypatch.setattr(c2, "pause", lambda *a, **k: None)
    out = c2.request("GET", "/contents/abc", auth=True, website=True)
    assert out["status"] == "ok"

    # rotate_token when pool.rotate returns same token:
    c3 = Gofile(token_pool=TokenPool(["tokA", "tokB"]))
    c3.token = "other"

    class _SamePool:
        def __len__(self) -> int:
            return 2

        def rotate(self, prev: Any) -> Any:
            return prev

    c3.token_pool = _SamePool()  # type: ignore[assignment]
    assert c3.rotate_token() is False
