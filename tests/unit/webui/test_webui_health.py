"""Web UI server, state, and the health endpoint."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.observability import Metrics
from gofile_tool.webui import WebUIServer, WebUIState, create_app


def test_webui_and_health(tmp_path: Path) -> None:
    strong = "S3cret-WebUI-Token-0123456789-abcdefXYZ"
    metrics = Metrics()
    state = WebUIState(metrics)
    server = create_app(metrics, token=strong)
    assert server.url().startswith("http://127.0.0.1:8787/")
    server.port = 0
    server.start()
    try:
        url = server.url()
        # The shell is public; the token stays in the fragment, never in the request URL.
        assert "?" not in url and url.endswith(f"#token={strong}")
        with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/") as response:
            body = response.read().decode()
            assert response.status == 200 and "gofile-tool" in body
            assert response.headers["Referrer-Policy"] == "no-referrer"
            assert "unsafe-inline" not in response.headers["Content-Security-Policy"]
        for asset, kind in (("static/app.js", "javascript"), ("static/app.css", "text/css")):
            with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/{asset}") as response:
                assert response.status == 200 and kind in response.headers["Content-Type"]
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.port}/api/health", headers={"X-GFT-Token": strong}
        )
        with urllib.request.urlopen(request) as response:
            payload = json.loads(response.read())
            assert payload["ok"] and "uptime_seconds" in payload
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{server.port}/api/health")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{server.port}/api/health?token={strong}")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{server.port}/api/nope", data=b"")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{server.port}/nope")
    finally:
        server.stop()
    assert state.token != strong and len(state.token) >= 32
    remote = WebUIState(Metrics(), token=strong)
    from gofile_tool.webui import WebUIServer

    with pytest.raises(GofileError):
        WebUIServer(remote, host="0.0.0.0")
    with pytest.raises(GofileError):
        WebUIServer(remote, host="0.0.0.0", allow_remote=True)
    with pytest.raises(GofileError):
        WebUIServer(WebUIState(Metrics()), host="10.0.0.5", allow_remote=True)
    assert WebUIServer(remote, host="10.0.0.5", allow_remote=True)


def test_webui_remaining_branches() -> None:
    metrics = Metrics()
    state = WebUIState(metrics, token="S3cret-WebUI-Token-0123456789-abcdefXYZ")
    server = WebUIServer(state, port=0)
    # Stop before start and stop twice exercise both false branches.
    server.stop()
    server.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.port}/",
            headers={"X-GFT-Token": "S3cret-WebUI-Token-0123456789-abcdefXYZ"},
        )
        with urllib.request.urlopen(request) as response:
            assert response.status == 200
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.port}/api/nope",
            headers={"X-GFT-Token": "S3cret-WebUI-Token-0123456789-abcdefXYZ"},
        )
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request)
        assert caught.value.code == 404
        # A query-string token never authenticates; only the header does.
        query = urllib.request.Request(
            f"http://127.0.0.1:{server.port}/api/health?token={state.token}", headers={}
        )
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(query)
        assert caught.value.code == 401
    finally:
        server.stop()
        server.stop()

    class FakeHTTPD:
        server_address = ("127.0.0.1", 12345)

        def serve_forever(self) -> None:
            return None

        def shutdown(self) -> None:
            return None

        def server_close(self) -> None:
            return None

    foreground = WebUIServer(
        WebUIState(Metrics(), token="S3cret-WebUI-Token-0123456789-abcdefXYZ"), port=0
    )
    original_httpd = foreground._httpd
    foreground._httpd = FakeHTTPD()  # type: ignore[assignment]
    assert foreground.start(background=False) is foreground
    foreground._httpd = original_httpd

    direct = WebUIServer(
        WebUIState(Metrics(), token="S3cret-WebUI-Token-0123456789-abcdefXYZ"), port=0
    )
    direct._httpd = FakeHTTPD()  # type: ignore[assignment]
    direct.serve_forever()
    direct.stop()
    # serve_forever() creates a non-background server when one is not present.
    created = WebUIServer(
        WebUIState(Metrics(), token="S3cret-WebUI-Token-0123456789-abcdefXYZ"), port=0
    )

    def fake_start(*, background: bool = True) -> WebUIServer:
        assert background is False
        created._httpd = FakeHTTPD()  # type: ignore[assignment]
        return created

    created.start = fake_start  # type: ignore[method-assign]
    created.serve_forever()


def test_webui_serve_forever_defensive_start_failure() -> None:
    server = WebUIServer(
        WebUIState(Metrics(), token="S3cret-WebUI-Token-0123456789-abcdefXYZ"), port=0
    )

    def failed_start(*, background: bool = True) -> WebUIServer:
        assert background is False
        return server

    server.start = failed_start  # type: ignore[method-assign]
    with pytest.raises(GofileError):
        server.serve_forever()
