"""Webhook URL validation and signed delivery with redaction."""

from __future__ import annotations

import json
from typing import Any, Optional

import pytest
import requests

from gofile_tool.errors import GofileError
from gofile_tool.jobs import webhooks


def test_webhook_url_validation() -> None:
    assert webhooks.validate_webhook_url("https://example.com/hook") == "https://example.com/hook"
    assert (
        webhooks.validate_webhook_url("http://127.0.0.1:9000/hook") == "http://127.0.0.1:9000/hook"
    )
    assert webhooks.validate_webhook_url("http://localhost/hook") == "http://localhost/hook"
    assert webhooks.validate_webhook_url("http://[::1]/hook") == "http://[::1]/hook"

    for bad in (
        "http://example.com/hook",
        "ftp://example.com/hook",
        "https://user:pw@example.com/hook",
    ):
        with pytest.raises(GofileError):
            webhooks.validate_webhook_url(bad)


def test_webhook_delivery_signing_and_redaction() -> None:
    captured: dict[str, Any] = {}

    class Resp:
        status_code = 204
        headers: dict[str, str] = {}

        def __enter__(self) -> "Resp":
            return self

        def __exit__(self, *args: object) -> None:
            pass

    class Session:
        def __enter__(self) -> "Session":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def post(
            self,
            url: str,
            data: bytes,
            headers: dict[str, str],
            timeout: float,
            allow_redirects: bool = True,
        ) -> Resp:
            captured["url"] = url
            captured["body"] = data
            captured["headers"] = headers
            captured["timeout"] = timeout
            captured["allow_redirects"] = allow_redirects
            return Resp()

    res = webhooks.send_webhook(
        "https://example.com/hook",
        "upload.complete",
        {"token": "secret", "nested": {"password": "p", "ok": 1}, "list": [{"secret": "s"}]},
        signing_key="key",
        session_factory=lambda: Session(),
    )
    assert res["ok"] is True and res["status_code"] == 204 and res["signed"] is True
    assert res["attempts"] == 1
    # A signed body is never replayed to a redirect target.
    assert captured["allow_redirects"] is False
    assert captured["headers"]["X-Gft-Signature-256"].startswith("sha256=")
    assert captured["headers"]["X-Gft-Delivery"]
    assert captured["headers"]["User-Agent"] == f"gofile-tool-webhook/{webhooks.__version__}"
    envelope = json.loads(captured["body"].decode("utf-8"))
    assert envelope["schema"] == "gft-webhook-v1"
    assert envelope["data"]["token"] == "[REDACTED]"
    assert envelope["data"]["nested"]["password"] == "[REDACTED]"
    assert envelope["data"]["nested"]["ok"] == 1
    assert envelope["data"]["list"][0]["secret"] == "[REDACTED]"

    # Unsigned delivery.
    res2 = webhooks.send_webhook(
        "https://example.com/hook", "ping", {"a": 1}, session_factory=lambda: Session()
    )
    assert res2["signed"] is False
    assert "X-Gft-Signature-256" not in captured["headers"]

    # A 5xx status is retried with backoff, then reported as a retryable network error.
    class FailResp(Resp):
        status_code = 500

    class FailSession(Session):
        def post(
            self,
            url: str,
            data: bytes,
            headers: dict[str, str],
            timeout: float,
            allow_redirects: bool = True,
        ) -> FailResp:
            captured["fail_posts"] = captured.get("fail_posts", 0) + 1
            captured["delivery_ids"] = captured.get("delivery_ids", []) + [
                headers["X-Gft-Delivery"]
            ]
            return FailResp()

    delays: list[float] = []
    with pytest.raises(GofileError, match="HTTP 500") as failed:
        webhooks.send_webhook(
            "https://example.com/hook",
            "ping",
            {},
            session_factory=lambda: FailSession(),
            sleep=delays.append,
        )
    assert failed.value.code == "NETWORK_ERROR" and failed.value.retryable is True
    assert captured["fail_posts"] == 3 and delays == [1.0, 2.0]
    # Every attempt carries the same delivery id so receivers can deduplicate.
    assert len(set(captured["delivery_ids"])) == 1

    # A transport failure becomes a network error.
    class BoomSession(Session):
        def post(
            self,
            url: str,
            data: bytes,
            headers: dict[str, str],
            timeout: float,
            allow_redirects: bool = True,
        ) -> Resp:
            raise requests.RequestException("boom")

    with pytest.raises(GofileError, match="delivery request failed"):
        webhooks.send_webhook(
            "https://example.com/hook",
            "ping",
            {},
            session_factory=lambda: BoomSession(),
            sleep=lambda _: None,
        )


class _HookResponse:
    def __init__(self, status: int, headers: Optional[dict[str, str]] = None) -> None:
        self.status_code = status
        self.headers = headers or {}

    def __enter__(self) -> "_HookResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _HookSession:
    def __init__(self, statuses: list[Any], headers: Optional[dict[str, str]] = None) -> None:
        self.statuses = list(statuses)
        self.headers = headers or {}
        self.posts = 0
        self.redirects: list[bool] = []

    def __enter__(self) -> "_HookSession":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def post(
        self,
        url: str,
        data: bytes,
        headers: dict[str, str],
        timeout: float,
        allow_redirects: bool = True,
    ) -> _HookResponse:
        self.posts += 1
        self.redirects.append(allow_redirects)
        status = self.statuses[min(self.posts - 1, len(self.statuses) - 1)]
        if isinstance(status, Exception):
            raise status
        return _HookResponse(status, self.headers)


def _send(session: _HookSession, **kwargs: Any) -> dict[str, Any]:
    return webhooks.send_webhook(
        "https://example.com/hook", "gft.test", {"a": 1}, session_factory=lambda: session, **kwargs
    )


def test_webhook_retries_only_transient_failures() -> None:
    delays: list[float] = []
    session = _HookSession([429, 204], {"Retry-After": "5"})
    assert _send(session, sleep=delays.append) == {
        "ok": True,
        "status_code": 204,
        "signed": False,
        "attempts": 2,
    }
    assert delays == [5.0] and session.posts == 2
    assert session.redirects == [False, False]

    # Malformed Retry-After falls back to exponential backoff.
    delays.clear()
    session = _HookSession([500, 503], {"Retry-After": "soon"})
    with pytest.raises(GofileError) as failed:
        _send(session, sleep=delays.append)
    assert failed.value.code == "NETWORK_ERROR" and failed.value.retryable is True
    assert delays == [1.0, 2.0] and session.posts == 3

    # An unreasonable Retry-After is capped.
    delays.clear()
    session = _HookSession([429, 429, 429], {"Retry-After": "999"})
    with pytest.raises(GofileError) as throttled:
        _send(session, sleep=delays.append)
    assert throttled.value.code == "RATE_LIMIT" and delays == [30.0, 30.0]

    # Connection errors are retried unless the budget is zero.
    delays.clear()
    session = _HookSession([requests.RequestException("reset")])
    with pytest.raises(GofileError) as offline:
        _send(session, retries=0, sleep=delays.append)
    assert offline.value.code == "NETWORK_ERROR" and session.posts == 1 and delays == []


def test_webhook_permanent_failures_are_not_retried() -> None:
    for status, code in (
        (401, "ACCESS_DENIED"),
        (403, "ACCESS_DENIED"),
        (400, "API_ERROR"),
        (404, "API_ERROR"),
        # A redirect is a failure, never a reason to replay the signed body elsewhere.
        (302, "API_ERROR"),
    ):
        session = _HookSession([status])
        with pytest.raises(GofileError) as caught:
            _send(session, sleep=lambda _: None)
        assert caught.value.code == code and caught.value.http_status == status
        assert session.posts == 1 and session.redirects == [False]
    for bad in (-1, True, "2"):
        with pytest.raises(GofileError) as invalid:
            _send(_HookSession([204]), retries=bad)
        assert invalid.value.code == "INVALID_INPUT"
