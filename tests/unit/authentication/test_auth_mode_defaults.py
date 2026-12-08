"""Regression tests for the default auth-mode audit finding (L-01).

`browser` cannot start Chromium as root and `api` cannot read content, so every
entry point now defaults to `auto` (QuickJS first, Chromium as fallback).
"""

from __future__ import annotations

import inspect
from typing import Any

import pytest

from gofile_tool import Gofile
from gofile_tool.authentication.provider import (
    AutoTokenProvider,
    BrowserTokenProvider,
    build_token_provider,
)
from gofile_tool.authentication.quickjs_provider import QuickJSTokenProvider
from gofile_tool.cli.parser import build_parser
from gofile_tool.errors import GofileError
from gofile_tool.jobs import download_queue, temp_downloads


def test_cli_defaults_to_auto() -> None:
    args = build_parser().parse_args(["info", "abc"])
    assert args.auth_mode == "auto"
    assert "auto" in build_parser().format_help()


def test_queue_and_check_parsers_default_to_auto() -> None:
    queue_args = download_queue.queue_parser().parse_args(["list", "--queue-dir", "q"])
    assert queue_args.auth_mode == "auto"
    check_args = temp_downloads._parser().parse_args(["list.txt"])
    assert check_args.auth_mode == "auto"


def test_queue_treats_a_non_default_auth_mode_as_an_execution_option(tmp_path: Any) -> None:
    # The default itself is not an execution option.
    assert download_queue.main(["list", "--queue-dir", str(tmp_path / "q")]) == 0
    assert (
        download_queue.main(["list", "--queue-dir", str(tmp_path / "q"), "--auth-mode", "browser"])
        == 2
    )


def test_mcp_launcher_and_server_default_to_auto(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    pytest.importorskip("mcp")
    from gofile_tool.integrations.mcp import launcher, server

    captured: dict[str, Any] = {}
    declared_default = inspect.signature(server.create_server).parameters["auth_mode"].default

    class FakeServer:
        def run(self, *, transport: str) -> None:
            captured["transport"] = transport

    monkeypatch.setattr(
        server, "create_server", lambda *a, **kw: captured.update(kw) or FakeServer()
    )
    read_root = tmp_path / "read"
    read_root.mkdir()
    assert launcher.main(["--read-root", str(read_root)]) == 0
    assert captured["auth_mode"] == "auto" and captured["transport"] == "stdio"
    assert declared_default == "auto"


def test_library_default_is_auto_with_quickjs_first() -> None:
    client = Gofile(token="tok", retries=0, deadline=5)
    try:
        assert client.auth_mode == "auto"
        assert isinstance(client.provider, AutoTokenProvider)
        assert isinstance(client.provider.quickjs, QuickJSTokenProvider)
        assert isinstance(client.provider.browser, BrowserTokenProvider)
    finally:
        client.close()
    assert isinstance(build_token_provider("auto"), AutoTokenProvider)
    assert isinstance(build_token_provider("browser"), BrowserTokenProvider)


def test_auto_falls_back_to_browser_when_quickjs_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auto = AutoTokenProvider()
    monkeypatch.setattr(
        auto.quickjs,
        "get",
        lambda token, timeout=15: (_ for _ in ()).throw(
            GofileError("WEBSITE_TOKEN_UNAVAILABLE", "no quickjs")
        ),
    )
    monkeypatch.setattr(auto.browser, "get", lambda token, timeout=45: "browser-wt")
    assert auto.get("tok") == "browser-wt"
    assert auto.backend == "browser"
