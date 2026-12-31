"""MCP launcher: the HTTP transport policy is explicit."""

from __future__ import annotations

import asyncio
import json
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


def test_bind_test_reports_the_bound_port(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """`--bind-test` binds once, prints JSON, and never starts a transport."""
    import json

    assert launcher.main(["--read-root", str(tmp_path), "--bind-test", "--port", "0"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["host"] == "127.0.0.1"
    assert payload["port"] > 0


def test_bind_test_reports_an_occupied_port(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A busy port is reported as JSON, not raised."""
    import json
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        port = busy.getsockname()[1]
        assert (
            launcher.main(["--read-root", str(tmp_path), "--bind-test", "--port", str(port)]) == 2
        )
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert "in use" in payload["error"]


def test_list_tools_reports_the_registrations(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """`--list-tools` prints what this policy would publish, without serving."""
    import json

    assert launcher.main(["--read-root", str(tmp_path), "--list-tools"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["server"] == "gofile-tool"
    assert payload["tools"] == ["gofile_plan_upload", "gofile_job_status"]
    assert payload["resources"] == []
    assert payload["resource_templates"] == []
    assert payload["prompts"] == ["pre-upload-checklist", "diagnose-failure", "safe-delete"]


def test_list_tools_reflects_a_wider_grant(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A network grant adds the remote tools, resources, and the content template."""
    import json

    monkeypatch.setenv("GOFILE_TOKEN", "test-token")
    flags = ["--allow-network", "--allow-account", "--allow-tree", "--allow-resources"]
    assert launcher.main(["--read-root", str(tmp_path), "--list-tools", *flags]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert "gofile_info" in payload["tools"]
    assert "gofile_repo_snapshots" not in payload["tools"]
    assert payload["resources"] == ["gft://quota", "gft://config", "gft://last-run"]
    assert payload["resource_templates"] == ["gofile://content/{code}"]


# --- the public server card (`.well-known/mcp/server-card.json`) --------------------------

from gofile_tool.integrations.mcp import auth as _auth  # noqa: E402


def _request(
    app: Any, *, path: str = _auth.SERVER_CARD_PATH, method: str = "GET"
) -> tuple[int, dict[str, Any], dict[bytes, bytes]]:
    """Drive one ASGI request through `app` and return `(status, body, headers)`."""
    state: dict[str, Any] = {}

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            state["status"] = message["status"]
            state["headers"] = {name.lower(): value for name, value in message.get("headers") or []}
        elif message["type"] == "http.response.body":
            state["body"] = message.get("body", b"")

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [],
        "query_string": b"",
        "http_version": "1.1",
    }
    asyncio.run(app(scope, receive, send))
    return state["status"], json.loads(state["body"]), state["headers"]


def _carded(tmp_path: Path, **overrides: Any) -> Any:
    """Build a real server whose HTTP app answers the card."""
    built = server.create_server(tmp_path)
    _auth.install_server_card(
        built,
        transport=overrides.get("transport", "streamable-http"),
        endpoint=overrides.get("endpoint", "https://files.example.test/mcp"),
        auth=overrides.get("auth", "bearer"),
        name="gofile-tool",
        version="9.9.9",
    )
    return built


def _request(
    app: Any, *, path: str = _auth.SERVER_CARD_PATH, method: str = "GET"
) -> tuple[int, dict[str, Any], dict[bytes, bytes]]:
    """Drive one ASGI request through `app` and return `(status, headers, body)`."""
    state: dict[str, Any] = {}

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            state["status"] = message["status"]
            state["headers"] = {name.lower(): value for name, value in message.get("headers") or []}
        elif message["type"] == "http.response.body":
            state["body"] = message.get("body", b"")

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [],
        "query_string": b"",
        "http_version": "1.1",
    }
    asyncio.run(app(scope, receive, send))
    return state["status"], json.loads(state["body"]), state["headers"]


def _carded(tmp_path: Path, **overrides: Any) -> Any:
    """Build a real server whose HTTP app answers the card."""
    built = server.create_server(tmp_path)
    _auth.install_server_card(
        built,
        transport=overrides.get("transport", "streamable-http"),
        endpoint=overrides.get("endpoint", "https://files.example.test/mcp"),
        auth=overrides.get("auth", "bearer"),
        name="gofile-tool",
        version="9.9.9",
    )
    return built


def test_server_card_publishes_the_live_surface(tmp_path: Path) -> None:
    app = _carded(tmp_path).streamable_http_app()

    status, card, headers = _request(app)

    assert status == 200
    assert headers[b"content-type"] == b"application/json"
    assert headers[b"cache-control"] == b"public, max-age=300"
    assert card["name"] == "gofile-tool"
    assert card["version"] == "9.9.9"
    assert card["transports"] == [
        {
            "type": "streamable-http",
            "url": "https://files.example.test/mcp",
            "authentication": {"type": "bearer"},
        }
    ]
    # The card is derived from the live registrations, so it lists what the grants allow.
    assert [tool["name"] for tool in card["tools"]] == ["gofile_plan_upload", "gofile_job_status"]
    assert all(tool["title"] for tool in card["tools"])
    assert all(tool["description"] for tool in card["tools"])
    assert card["prompts"]
    # No token, root path, or credential ever reaches the card.
    rendered = json.dumps(card)
    assert "GOFILE_TOKEN" not in rendered
    assert str(tmp_path) not in rendered


def test_server_card_is_cached_and_answers_get_only(tmp_path: Path) -> None:
    built = _carded(tmp_path)
    app = built.streamable_http_app()

    first = _request(app)[1]
    calls: list[str] = []
    original = _auth.build_card

    async def counting(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append("built")
        return await original(*args, **kwargs)

    _auth.build_card = counting
    try:
        assert _request(app)[1] == first
    finally:
        _auth.build_card = original
    assert calls == []  # the second request is served from the cached body

    status, payload, headers = _request(app, method="POST")
    assert status == 405
    assert headers[b"allow"] == b"GET"
    assert payload["error"] == "not_found"


def test_server_card_lets_every_other_request_through(tmp_path: Path) -> None:
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route

    async def handler(request: Any) -> PlainTextResponse:
        return PlainTextResponse("transport")

    app = Starlette(routes=[Route("/mcp", handler)])
    state: dict[str, Any] = {}

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            state["status"] = message["status"]
        elif message["type"] == "http.response.body":
            state["body"] = message.get("body", b"")

    guarded = _auth.ServerCardMiddleware(
        app,
        server=server.create_server(tmp_path),
        transport="streamable-http",
        endpoint="https://files.example.test/mcp",
        auth="none",
        name="gofile-tool",
        version="9.9.9",
    )

    async def exercise() -> None:
        await guarded(
            {
                "type": "http",
                "method": "GET",
                "path": "/mcp",
                "headers": [],
                "query_string": b"",
                "http_version": "1.1",
            },
            receive,
            send,
        )

    asyncio.run(exercise())
    assert state["status"] == 200
    assert state["body"] == b"transport"


def test_server_card_flag_is_explicit_about_its_transport(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "read"
    root.mkdir()
    base = ["--read-root", str(root)]

    assert launcher.main([*base, "--server-card"]) == 2
    assert "--server-card require --transport streamable-http" in capsys.readouterr().err

    for url, expected in (
        ("ftp://files.example.test/mcp", "must be an absolute http(s) URL"),
        ("https://user:pw@files.example.test/mcp", "must be no embedded credentials"),
        ("https://files.example.test/mcp?x=1", "must be no query or fragment"),
        ("https://files.example.test:99999/mcp", "not a valid URL"),
        ("https://files.example.test:0/mcp", "port is out of range"),
        ("https://" + "a" * 3000 + "/mcp", "too long"),
    ):
        assert (
            launcher.main(
                [*base, "--transport", "streamable-http", "--server-card", f"--public-url={url}"]
            )
            == 2
        )
        assert expected in capsys.readouterr().err

    assert (
        launcher.main(
            [*base, "--transport", "streamable-http", "--public-url=https://files.example.test/mcp"]
        )
        == 2
    )
    assert "--public-url requires --server-card" in capsys.readouterr().err


def test_launcher_wires_the_card_ahead_of_the_bearer_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from gofile_tool.integrations.mcp import auth
    from gofile_tool.integrations.mcp import auth as module

    order: list[str] = []
    captured: dict[str, Any] = {}

    class Fake:
        def run(self, *, transport: str, **kwargs: Any) -> None:
            captured["transport"] = transport

    monkeypatch.setattr(server, "create_server", lambda *a, **kw: Fake())
    monkeypatch.setattr(launcher, "_preflight_bind", lambda host, port: None)
    monkeypatch.setattr(
        auth, "install_bearer_guard", lambda srv, token, factory=None: order.append("bearer")
    )
    monkeypatch.setattr(
        module,
        "install_server_card",
        lambda srv, **kwargs: (order.append("card"), captured.update(kwargs)),
    )
    root = tmp_path / "read"
    root.mkdir()
    token_file = tmp_path / "token"
    token_file.write_text("s3cret\n")
    token_file.chmod(0o600)  # the launcher refuses a token file other users can read

    code = launcher.main(
        [
            "--read-root",
            str(root),
            "--transport",
            "streamable-http",
            "--http-token-file",
            str(token_file),
            "--server-card",
            "--public-url",
            "https://files.example.test/mcp",
        ]
    )

    assert code == 0
    # The card is installed last, so it answers before the bearer guard rejects the crawler.
    assert order == ["bearer", "card"]
    assert captured["endpoint"] == "https://files.example.test/mcp"
    assert captured["auth"] == "bearer"
    assert captured["transport"] == "streamable-http"
    assert captured["name"] == "gofile-tool"

    # Without --public-url the card advertises the bind address it can verify.
    order.clear()
    assert (
        launcher.main(["--read-root", str(root), "--transport", "streamable-http", "--server-card"])
        == 0
    )
    assert captured["endpoint"] == "http://127.0.0.1:8000/mcp"
    assert captured["auth"] == "none"
    capsys.readouterr()
