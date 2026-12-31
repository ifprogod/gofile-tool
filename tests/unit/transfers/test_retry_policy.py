"""Retry policy: uncommitted-upload replay, guest creation opt-in, error classification."""

from __future__ import annotations

import errno
from typing import Any

import pytest
import requests

from gofile_tool import Gofile
from gofile_tool.errors import GofileError
from tests.support.http import Response, network

OK_PAYLOAD = {"status": "ok", "data": {"id": "abc", "size": 3, "name": "source"}}


@pytest.fixture
def source(tmp_path: Any) -> Any:
    path = tmp_path / "source"
    path.write_bytes(b"abc")
    return path


def _drain_post(session: Any, responses: list[Any], bodies: list[bytes]) -> None:
    queue = list(responses)

    def post(url: str, **kw: Any) -> Any:
        bodies.append(b"".join(iter(lambda: kw["data"].read(65536), b"")))
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    session.post.side_effect = post


def test_upload_replays_only_provably_uncommitted_failures(
    monkeypatch: pytest.MonkeyPatch, source: Any, g: Any
) -> None:
    s = network(monkeypatch, g, [])
    paused: list[tuple[int, str | None]] = []
    g.pause = lambda attempt, end, retry_after=None: paused.append((attempt, retry_after))
    g.retries = 2
    bodies: list[bytes] = []

    # 1) A retryable rejection from the service: the request never committed.
    _drain_post(
        s,
        [Response(status=503, payload={"status": "error-server"}), Response(payload=OK_PAYLOAD)],
        bodies,
    )
    out = g.upload(str(source))
    assert out["ok"] is True and len(bodies) == 2
    assert all(b"abc" in body for body in bodies)
    assert paused == [(0, None)]

    # 2) A connect-phase timeout means nothing was sent.
    bodies.clear()
    _drain_post(s, [requests.ConnectTimeout("connect"), Response(payload=OK_PAYLOAD)], bodies)
    assert g.upload(str(source))["ok"] is True and len(bodies) == 2

    # 3) A rate limit is replayed and keeps its own code once the budget is spent.
    bodies.clear()
    paused.clear()
    _drain_post(s, [Response(status=429, payload={"status": "error-rateLimit"})] * 3, bodies)
    with pytest.raises(GofileError) as exc:
        g.upload(str(source))
    assert exc.value.code == "RATE_LIMIT" and len(bodies) == 3
    assert "gave up after 3 attempt(s)" in str(exc.value)
    assert paused == [(0, None), (1, None)]

    # 4) An ambiguous failure after bytes were sent is never replayed.
    bodies.clear()
    _drain_post(s, [requests.ReadTimeout("read")], bodies)
    with pytest.raises(GofileError) as exc2:
        g.upload(str(source))
    assert exc2.value.code == "NETWORK_ERROR" and len(bodies) == 1
    assert "No automatic replay was attempted" in str(exc2.value)

    # 5) Non-retryable rejections fail immediately.
    bodies.clear()
    _drain_post(s, [Response(status=403, payload={"status": "error-wrongToken"})], bodies)
    with pytest.raises(GofileError) as exc3:
        g.upload(str(source))
    assert exc3.value.code == "ACCESS_DENIED" and len(bodies) == 1

    # 6) Without a retry budget a retryable rejection is final.
    g.retries = 0
    bodies.clear()
    _drain_post(s, [Response(status=500, payload={"status": "error-server"})], bodies)
    with pytest.raises(GofileError) as exc4:
        g.upload(str(source))
    assert exc4.value.code == "NETWORK_ERROR" and len(bodies) == 1


def test_cli_boundary_maps_requests_errors_to_network_error() -> None:
    from gofile_tool.cli.engine import _map_exception

    for exc in (requests.ReadTimeout("x"), requests.ConnectionError("x")):
        mapped = _map_exception(exc)
        assert mapped.code == "NETWORK_ERROR" and mapped.retryable is True
    assert _map_exception(OSError("disk")).code == "FILESYSTEM_ERROR"


def test_busy_port_is_not_reported_as_a_filesystem_failure() -> None:
    """`serve`/`webui` binding a taken port must not answer "check free space"."""
    from gofile_tool.cli.engine import _map_exception

    busy = OSError(errno.EADDRINUSE, "Address already in use")
    mapped = _map_exception(busy)
    assert mapped.code == "INVALID_INPUT"
    assert "Address already in use" in str(mapped)
    assert "--port 0" in str(mapped)


def test_guest_creation_replay_is_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    created = {"n": 0}

    class Session:
        def __enter__(self) -> Session:
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def request(self, method: str, url: str, **kw: Any) -> Any:
            created["n"] += 1
            if created["n"] < 3:
                return Response(status=429, payload={"status": "error-rateLimit"})
            return Response(
                payload={"status": "ok", "data": {"token": "guest-tok", "rootFolder": "r"}}
            )

    for retry_guest, expected in ((False, 1), (True, 3)):
        created["n"] = 0
        client = Gofile(
            token=None, auth_mode="api", retries=2, retry_guest=retry_guest, timeout=5, deadline=30
        )
        monkeypatch.setattr(client, "session", lambda: Session())
        monkeypatch.setattr(client, "pause", lambda attempt, end, retry_after=None: None)
        client.token = None

        monkeypatch.delenv("GOFILE_TOKEN", raising=False)
        if retry_guest:
            assert client.new_account() is True and client.token == "guest-tok"
        else:
            with pytest.raises(GofileError) as exc:
                client.new_account()
            assert exc.value.code == "RATE_LIMIT"
            assert "No automatic replay was attempted" in str(exc.value)
        assert created["n"] == expected, retry_guest

    created["n"] = 0
    client = Gofile(
        token=None, auth_mode="api", retries=1, retry_guest=True, timeout=5, deadline=30
    )
    monkeypatch.setattr(client, "session", lambda: Session())
    monkeypatch.setattr(client, "pause", lambda attempt, end, retry_after=None: None)
    client.token = None
    with pytest.raises(GofileError) as exc2:
        client.new_account()
    assert exc2.value.code == "RATE_LIMIT" and created["n"] == 2
    assert "2 attempt(s) were made" in str(exc2.value)


def test_store_status_classification_matches_the_download_path() -> None:
    from gofile_tool.transfers.fetch import transient_status_error

    limited = transient_status_error(429, "Pack part fetch")
    assert limited.code == "RATE_LIMIT" and limited.retryable is True
    unavailable = transient_status_error(503, "Pack part fetch")
    assert unavailable.code == "NETWORK_ERROR" and unavailable.retryable is True
    denied = transient_status_error(403, "Pack part fetch")
    assert denied.code == "ACCESS_DENIED" and denied.retryable is False
    assert denied.http_status == 403
    assert transient_status_error(401, "Remote slice").code == "ACCESS_DENIED"
    missing = transient_status_error(404, "Archive index fetch")
    assert missing.code == "NOT_FOUND" and missing.retryable is False
    assert transient_status_error(410, "Archive index fetch").code == "NOT_FOUND"
    other = transient_status_error(400, "Remote slice")
    assert other.code == "NETWORK_ERROR" and other.retryable is False
