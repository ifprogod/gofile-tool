"""MCP launcher: the HTTP transport policy is explicit."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")

from gofile_tool.integrations.mcp import launcher, server  # noqa: E402


def test_launcher_http_policy_is_explicit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    captured: dict[str, Any] = {}

    class Fake:
        def run(self, *, transport: str, **kwargs: Any) -> None:
            captured.update(transport=transport, **kwargs)

    monkeypatch.setattr(server, "create_server", lambda *a, **kw: Fake())
    # The bind preflight has its own tests; this one only checks the policy that is passed on.
    monkeypatch.setattr(launcher, "_preflight_bind", lambda host, port: None)
    root = tmp_path / "read"
    root.mkdir()
    base = ["--read-root", str(root)]

    # HTTP-only flags are rejected on stdio instead of silently ignored.
    for flag in ("--host=0.0.0.0", "--port=9000", "--path=/x"):
        assert launcher.main([*base, flag]) == 2
        assert "require --transport streamable-http" in capsys.readouterr().err

    def policy() -> dict[str, Any]:
        return {key: value for key, value in captured.items() if key != "transport_security"}

    # The bind policy is passed explicitly, never left to SDK defaults.
    assert launcher.main([*base, "--transport", "streamable-http"]) == 0
    assert policy() == {
        "transport": "streamable-http",
        "host": "127.0.0.1",
        "port": 8000,
        "streamable_http_path": "/mcp",
    }
    assert capsys.readouterr().err == ""

    assert (
        launcher.main(
            [
                *base,
                "--transport",
                "streamable-http",
                "--host",
                "0.0.0.0",
                "--port",
                "9001",
                "--path",
                "/gft",
            ]
        )
        == 0
    )
    assert policy() == {
        "transport": "streamable-http",
        "host": "0.0.0.0",
        "port": 9001,
        "streamable_http_path": "/gft",
    }
    assert "bound to 0.0.0.0" in capsys.readouterr().err

    for flag in (
        "--host=",
        "--host=a b",
        "--host=a/b",
        "--host=127.0.0.1:8000",
        "--host=bad_host",
        "--host=a..b",
        "--host=-lead",
        "--host=http://example.com",
        "--host=" + "h" * 254,
        "--port=0",
        "--port=65536",
        "--path=mcp",
        "--path=/a b",
        "--path=/a?b",
        "--path=/a#b",
        "--path=/" + "p" * 256,
    ):
        assert launcher.main([*base, "--transport", "streamable-http", flag]) == 2
        assert "Invalid MCP policy" in capsys.readouterr().err

    assert [
        launcher._is_loopback(host)
        for host in ("localhost", "LOCALHOST", "127.0.0.1", "::1", "0.0.0.0", "example.com")
    ] == [True, True, True, True, False, False]


def test_sse_transport_uses_the_http_policy_with_legacy_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Legacy `sse` shares the bind policy; `--path` defaults to `/sse` there."""
    captured: dict[str, Any] = {}

    class Fake:
        def run(self, *, transport: str, **kwargs: Any) -> None:
            captured.update(transport=transport, **kwargs)

    monkeypatch.setattr(server, "create_server", lambda *a, **kw: Fake())
    monkeypatch.setattr(launcher, "_preflight_bind", lambda host, port: None)
    monkeypatch.delenv("GFT_MCP_HTTP_TOKEN", raising=False)
    root = tmp_path / "read"
    root.mkdir()
    base = ["--read-root", str(root), "--transport", "sse"]

    assert launcher.main(base) == 0
    assert {k: v for k, v in captured.items() if k != "transport_security"} == {
        "transport": "sse",
        "host": "127.0.0.1",
        "port": 8000,
        "sse_path": "/sse",
    }
    assert captured["transport_security"] is not None
    assert capsys.readouterr().err == ""

    # An explicit path wins, and the HTTP-only flag set behaves as on streamable-http.
    assert launcher.main([*base, "--path", "/legacy", "--port", "9002"]) == 0
    assert captured["sse_path"] == "/legacy" and captured["port"] == 9002
    assert launcher.main(["--read-root", str(root), "--path", "/x"]) == 2
    assert "require --transport streamable-http" in capsys.readouterr().err
    for flag in ("--port=0", "--path=mcp"):
        assert launcher.main([*base, flag]) == 2
        assert "Invalid MCP policy" in capsys.readouterr().err
