"""Regression tests: the Web UI shell is public, its data endpoints require the token.

The shell is public and data-free, data endpoints require the header token, the
token travels in the URL fragment, and every unsafe bind/port/token combination
is refused with INVALID_INPUT instead of an internal error.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.observability import Metrics
from gofile_tool.webui import WebUIServer, WebUIState, create_app

STRONG = "S3cret-WebUI-Token-0123456789-abcdefXYZ"


def _state(token: Any = None) -> WebUIState:
    return WebUIState(Metrics(), token=token)


def test_explicit_tokens_must_be_long_and_varied() -> None:
    assert _state(STRONG).token == STRONG
    assert _state().token != STRONG
    for weak in ("short", "a" * 40, "ab" * 16, 12345678901234567890123456789012):
        with pytest.raises(GofileError) as err:
            _state(weak)
        assert err.value.code == "INVALID_INPUT"
        assert err.value.exit_code == 2


def test_ports_outside_the_valid_range_are_invalid_input() -> None:
    state = _state(STRONG)
    for port in (65536, -1, 1.5, True, "8080"):
        with pytest.raises(GofileError) as err:
            WebUIServer(state, port=port)  # type: ignore[arg-type]
        assert err.value.code == "INVALID_INPUT"
        assert err.value.exit_code == 2
    # Port 0 asks the OS for an ephemeral port and stays valid.
    assert WebUIServer(state, port=0).port == 0


def test_wildcard_and_unapproved_remote_binds_are_refused() -> None:
    state = _state(STRONG)
    for host in ("", "*", "[::]", "0.0.0.0", "::"):
        with pytest.raises(GofileError) as wildcard:
            WebUIServer(state, host=host, allow_remote=True)
        assert wildcard.value.code == "INVALID_INPUT"

    for host in ("10.0.0.5", "ui.example.test"):
        with pytest.raises(GofileError) as remote:
            WebUIServer(state, host=host)
        assert remote.value.code == "INVALID_INPUT"
        assert WebUIServer(state, host=host, allow_remote=True).host == host

    # A generated token is never strong enough for a non-loopback bind.
    with pytest.raises(GofileError) as implicit:
        WebUIServer(_state(), host="10.0.0.5", allow_remote=True)
    assert implicit.value.code == "INVALID_INPUT"

    for host in ("127.0.0.1", "localhost", "::1"):
        assert WebUIServer(state, host=host, port=0).host == host


def test_token_travels_in_the_fragment_and_data_needs_the_header_token() -> None:
    server = create_app(Metrics(), token=STRONG)
    server.port = 0
    server.start()
    try:
        url = server.url()
        assert url == f"http://127.0.0.1:{server.port}/#token={STRONG}"
        base = f"http://127.0.0.1:{server.port}"
        with urllib.request.urlopen(f"{base}/") as response:
            body = response.read().decode()
            assert response.status == 200
            assert STRONG not in body
            assert response.headers["Referrer-Policy"] == "no-referrer"
            assert response.headers["X-Content-Type-Options"] == "nosniff"
            assert response.headers["X-Frame-Options"] == "DENY"
            assert response.headers["Content-Security-Policy"] == (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            )
        request = urllib.request.Request(f"{base}/api/health", headers={"X-GFT-Token": STRONG})
        with urllib.request.urlopen(request) as response:
            assert json.loads(response.read())["ok"] is True
        for denied in (f"{base}/api/health", f"{base}/api/health?token={STRONG}"):
            with pytest.raises(urllib.error.HTTPError) as http_error:
                urllib.request.urlopen(denied)
            assert http_error.value.code == 401
    finally:
        server.stop()
