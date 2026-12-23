"""MCP launcher: streamable-http bearer auth is explicit and enforced at the ASGI layer."""

from __future__ import annotations

import asyncio
import stat
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")

from gofile_tool.integrations.mcp import launcher, server  # noqa: E402
from gofile_tool.integrations.mcp.auth import (  # noqa: E402
    BearerAuthMiddleware,
    install_bearer_guard,
)


def _drive(token: str, scope: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """Run one guarded request against a recording inner app; return (sent, inner_calls)."""
    sent: list[dict[str, Any]] = []
    state = {"inner": 0}

    async def inner(scope: dict[str, Any], receive: Any, send: Any) -> None:
        state["inner"] += 1

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    middleware = BearerAuthMiddleware(inner, token=token)
    asyncio.run(middleware(scope, receive, send))
    return sent, state["inner"]


def _status(sent: list[dict[str, Any]]) -> int:
    return next(message["status"] for message in sent if message["type"] == "http.response.start")


def _headers(sent: list[dict[str, Any]]) -> dict[bytes, bytes]:
    start = next(message for message in sent if message["type"] == "http.response.start")
    return dict(start["headers"])


def test_bearer_middleware_enforces_the_token_on_http_scopes() -> None:
    # No header: 401 with the WWW-Authenticate challenge, inner app never runs.
    sent, inner = _drive("s3cret", {"type": "http", "headers": []})
    assert _status(sent) == 401
    assert _headers(sent)[b"www-authenticate"] == b'Bearer realm="gft-mcp"'
    assert inner == 0

    # Wrong secret and a non-Bearer scheme are refused the same way.
    for presented in (b"Bearer wrong", b"Basic s3cret", b"Bearer"):
        sent, inner = _drive("s3cret", {"type": "http", "headers": [(b"authorization", presented)]})
        assert _status(sent) == 401
        assert inner == 0

    # The correct token passes; the scheme match is case-insensitive per RFC 9110.
    for presented in (b"Bearer s3cret", b"bearer s3cret"):
        sent, inner = _drive("s3cret", {"type": "http", "headers": [(b"authorization", presented)]})
        assert sent == []
        assert inner == 1

    # Lifespan scopes bypass the guard so the session manager still starts.
    sent, inner = _drive("s3cret", {"type": "lifespan"})
    assert sent == [] and inner == 1


def test_launcher_wires_the_guard_into_the_sdk_app_factory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from starlette.applications import Starlette

    class Fake:
        def __init__(self) -> None:
            self.captured: dict[str, Any] = {}

        def run(self, *, transport: str, **kwargs: Any) -> None:
            self.captured.update(transport=transport, **kwargs)

        def streamable_http_app(self, **kwargs: Any) -> Any:
            return Starlette()

    fake = Fake()
    monkeypatch.setattr(server, "create_server", lambda *a, **kw: fake)
    monkeypatch.setattr(launcher, "_preflight_bind", lambda host, port: None)
    monkeypatch.delenv("GFT_MCP_HTTP_TOKEN", raising=False)
    root = tmp_path / "read"
    root.mkdir()
    token_file = tmp_path / "http.token"
    token_file.write_text("s3cret-bearer\n", encoding="ascii")
    token_file.chmod(stat.S_IRUSR | stat.S_IWUSR)

    assert (
        launcher.main(
            [
                "--read-root",
                str(root),
                "--transport",
                "streamable-http",
                "--http-token-file",
                str(token_file),
            ]
        )
        == 0
    )
    assert capsys.readouterr().err == ""
    # The run path itself is unchanged: the SDK still receives the explicit bind policy.
    assert fake.captured["transport"] == "streamable-http"
    assert fake.captured["host"] == "127.0.0.1"
    # The factory the SDK calls now returns an app wrapped with the guard.
    app = fake.streamable_http_app(streamable_http_path="/mcp")
    assert app.user_middleware[0].cls is BearerAuthMiddleware
    assert app.user_middleware[0].kwargs == {"token": "s3cret-bearer"}


def test_bearer_sources_are_explicitly_validated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "read"
    root.mkdir()
    base = ["--read-root", str(root), "--transport", "streamable-http"]
    monkeypatch.delenv("GFT_MCP_HTTP_TOKEN", raising=False)

    # The flag is HTTP-only, exactly like --host/--port/--path.
    assert launcher.main(["--read-root", str(root), "--http-token-file", str(tmp_path / "t")]) == 2
    assert "require --transport streamable-http" in capsys.readouterr().err

    # Flag and environment variable together are ambiguous, not silently prioritized.
    token_file = tmp_path / "http.token"
    token_file.write_text("from-file", encoding="ascii")
    token_file.chmod(stat.S_IRUSR | stat.S_IWUSR)
    monkeypatch.setenv("GFT_MCP_HTTP_TOKEN", "from-env")
    assert launcher.main([*base, "--http-token-file", str(token_file)]) == 2
    assert "not both" in capsys.readouterr().err

    # An unreadable file is a policy error before the server starts.
    monkeypatch.delenv("GFT_MCP_HTTP_TOKEN", raising=False)
    assert launcher.main([*base, "--http-token-file", str(tmp_path / "missing")]) == 2
    assert "--http-token-file" in capsys.readouterr().err

    # The ambient variable must look like a token: non-empty printable ASCII, bounded size.
    monkeypatch.setenv("GFT_MCP_HTTP_TOKEN", "has space")
    assert launcher.main(base) == 2
    assert "GFT_MCP_HTTP_TOKEN" in capsys.readouterr().err

    # The environment variable alone is a complete source: the guard is installed with it.
    from starlette.applications import Starlette

    class EnvFake:
        def run(self, *, transport: str, **kwargs: Any) -> None:
            pass

        def streamable_http_app(self, **kwargs: Any) -> Any:
            return Starlette()

    monkeypatch.setenv("GFT_MCP_HTTP_TOKEN", "env-only-token")
    fake = EnvFake()
    monkeypatch.setattr(server, "create_server", lambda *a, **kw: fake)
    monkeypatch.setattr(launcher, "_preflight_bind", lambda host, port: None)
    assert launcher.main(base) == 0
    assert capsys.readouterr().err == ""
    app = fake.streamable_http_app(streamable_http_path="/mcp")
    assert app.user_middleware[0].cls is BearerAuthMiddleware
    assert app.user_middleware[0].kwargs == {"token": "env-only-token"}


def test_non_loopback_warning_points_at_the_token_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Fake:
        def run(self, *, transport: str, **kwargs: Any) -> None:
            pass

    monkeypatch.setattr(server, "create_server", lambda *a, **kw: Fake())
    monkeypatch.setattr(launcher, "_preflight_bind", lambda host, port: None)
    monkeypatch.delenv("GFT_MCP_HTTP_TOKEN", raising=False)
    root = tmp_path / "read"
    root.mkdir()

    assert (
        launcher.main(
            ["--read-root", str(root), "--transport", "streamable-http", "--host", "0.0.0.0"]
        )
        == 0
    )
    err = capsys.readouterr().err
    assert "bound to 0.0.0.0" in err
    assert "--http-token-file" in err


def test_install_bearer_guard_requires_the_sdk_factory() -> None:
    with pytest.raises(RuntimeError, match="unavailable"):
        install_bearer_guard(object(), "token")


def test_bearer_guard_wraps_the_sse_app_factory() -> None:
    from starlette.applications import Starlette

    class SseFake:
        def sse_app(self, **kwargs: Any) -> Any:
            return Starlette()

    fake = SseFake()
    install_bearer_guard(fake, "legacy-token", factory="sse_app")
    app = fake.sse_app(sse_path="/sse")
    assert app.user_middleware[0].cls is BearerAuthMiddleware
    assert app.user_middleware[0].kwargs == {"token": "legacy-token"}
