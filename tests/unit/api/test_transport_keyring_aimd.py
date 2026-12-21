"""Transport: keyring resolution and AIMD success, network, and API error paths."""

from __future__ import annotations

from typing import Any

import pytest
import requests

from gofile_tool.api.transport import Transport
from gofile_tool.errors import GofileError


class _Resp:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload
        self.headers: dict[str, str] = {}

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload

    def __enter__(self) -> _Resp:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _Provider:
    def get(self, token: str, timeout: float = 45, window_offset: int = 0) -> str:  # noqa: ARG002
        return "website-token"


class _Session:
    def __init__(self, responder: Any) -> None:
        self._responder = responder

    def __enter__(self) -> _Session:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        return self._responder(method, url, **kwargs)


def _transport(responder: Any, *, retries: int = 0) -> Transport:
    client = Transport(
        token="token",
        provider=_Provider(),
        auth_mode="api",
        retries=retries,
        adaptive_rate=True,
    )
    client.session = lambda: _Session(responder)  # type: ignore[method-assign]
    return client


def test_transport_keyring_and_aimd_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    monkeypatch.setattr(
        "gofile_tool.authentication.keyring_store.get_keyring_secret",
        lambda spec: "keyring-token",
    )
    keyed = Transport(provider=_Provider(), auth_mode="api", keyring_account="acct", token=None)
    assert keyed.token == "keyring-token"

    client = _transport(lambda *a, **k: _Resp(200, {"status": "ok", "data": {"x": 1}}))
    assert client.request("GET", "/contents/x", auth=False)["data"] == {"x": 1}
    assert client.aimd is not None
    assert client.aimd.snapshot()["in_flight"] == 0


def test_transport_aimd_network_and_api_error_paths() -> None:
    def network_failure(*args: Any, **kwargs: Any) -> Any:
        raise requests.ConnectionError("offline")

    client = _transport(network_failure)
    with pytest.raises(GofileError, match="connection error"):
        client.request("GET", "/contents/x", auth=False)
    assert client.aimd is not None and client.aimd.throttles == 1

    limited = _transport(lambda *a, **k: _Resp(429, {"status": "error-rateLimit"}))
    with pytest.raises(GofileError) as rate:
        limited.request("GET", "/contents/x", auth=False)
    assert rate.value.code == "RATE_LIMIT"
    assert limited.aimd is not None and limited.aimd.throttles == 1

    denied = _transport(lambda *a, **k: _Resp(403, {"status": "error-notOwner"}))
    with pytest.raises(GofileError) as forbidden:
        denied.request("GET", "/contents/x", auth=False)
    assert forbidden.value.code == "ACCESS_DENIED"
    assert denied.aimd is not None and denied.aimd.throttles == 0


def test_transport_max_rps_builds_and_invokes_the_request_limiter() -> None:
    from gofile_tool.transfers.limiter import RequestLimiter

    off = _transport(lambda *a, **k: _Resp(200, {"status": "ok", "data": {}}))
    assert off.request_limiter is None

    client = Transport(
        token="token",
        provider=_Provider(),
        auth_mode="api",
        retries=0,
        max_rps=5,
    )
    client.session = lambda: _Session(lambda *a, **k: _Resp(200, {"status": "ok", "data": {}}))
    assert isinstance(client.request_limiter, RequestLimiter)

    seen: list[tuple[float | None, object]] = []
    real = client.request_limiter

    def spy(end: float | None = None, cancel: object = None) -> None:
        seen.append((end, cancel))

    client.request_limiter.acquire = spy  # type: ignore[method-assign]
    client.request("GET", "/contents/x", auth=False)
    assert len(seen) == 1 and seen[0][1] is client.cancel_event
    assert real is not None and real.interval == pytest.approx(0.2)

    with pytest.raises(GofileError) as invalid:
        Transport(token="token", provider=_Provider(), auth_mode="api", max_rps=-1)
    assert invalid.value.code == "INVALID_INPUT"
