"""Offline contract tests for opt-in live smoke helpers; never contact Gofile."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_smoke_helpers_use_documented_create_folder_casing():
    root = Path(__file__).resolve().parents[2]
    for script in (root / "tools" / "smoke").glob("*.py"):
        assert '"/contents/createfolder"' not in script.read_text(), script.name
        if script.name in {
            "validate_live_mcp.py",
            "validate_live_transfers.py",
            "validate_live_upload_jobs.py",
        }:
            assert '"/accounts/website"' not in script.read_text(), script.name


def test_mcp_smoke_uses_current_sdk_fields(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from mcp.types import CallToolResult, TextContent

    from tools.smoke import validate_live_mcp as smoke

    (tmp_path / "source").mkdir()
    (tmp_path / "download").mkdir()
    payload = b"synthetic fixture"
    (tmp_path / "download" / "probe.txt").write_bytes(payload)

    def reply(*, error=False):
        return CallToolResult(
            content=[TextContent(type="text", text="fixture")],
            structured_content={"ok": not error},
            is_error=error,
        )

    class Session:
        def __init__(self, *_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def initialize(self):
            return SimpleNamespace(
                protocol_version="2025-11-25", server_info=SimpleNamespace(name="gofile-tool")
            )

        async def list_tools(self):
            return SimpleNamespace(tools=[SimpleNamespace(name="gofile_plan_upload")])

        async def call_tool(self, name, arguments):
            return reply(
                error=name == "gofile_download" and arguments.get("directory") == "../escape"
            )

    @asynccontextmanager
    async def stdio(_parameters):
        yield None, None

    monkeypatch.setattr(smoke, "stdio_client", stdio)
    monkeypatch.setattr(smoke, "ClientSession", Session)
    report = asyncio.run(smoke.exercise(tmp_path, "synthetic-token", "synthetic-folder", payload))
    assert report["ok"] is True
    assert report["protocol"] == "2025-11-25"
    assert report["path_escape_denied"] is True
    assert report["token_absent_from_responses"] is True


@pytest.mark.parametrize(
    "name", ["validate_live_mcp", "validate_live_transfers", "validate_live_upload_jobs"]
)
def test_live_helper_resolves_root_with_documented_account_api_without_network(
    name, tmp_path, monkeypatch
):
    import importlib
    import sys

    if name == "validate_live_mcp":
        pytest.importorskip("mcp")
    from gofile_tool.errors import GofileError

    smoke = importlib.import_module(f"tools.smoke.{name}")
    observed = []

    class FakeClient:
        root = None

        def __init__(self, **_):
            pass

        def new_account(self):
            pass

        def info(self, *_args, **_kwargs):
            raise GofileError("ACCESS_DENIED", "synthetic read failure")

        def request(self, method, path, **kwargs):
            observed.append((method, path, kwargs))
            if path == "/accounts/getid":
                return {"data": {"id": "account-id"}}
            if path == "/accounts/account-id":
                return {"data": {"rootFolder": "root-id"}}
            if path == "/contents/createFolder":
                raise GofileError("ACCESS_DENIED", "synthetic mutation denied")
            raise AssertionError(path)

    args = [name, "--allow-remote-mutations", "--output", str(tmp_path / "result.json")]
    if name == "validate_live_transfers":
        args.extend(["--target", "synthetic-content"])
    monkeypatch.setattr(smoke, "Gofile", FakeClient)
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.chdir(tmp_path)
    assert smoke.main() == 1
    assert [(method, path) for method, path, _ in observed] == [
        ("GET", "/accounts/getid"),
        ("GET", "/accounts/account-id"),
        ("POST", "/contents/createFolder"),
    ]
    assert observed[-1][2]["json"]["parentFolderId"] == "root-id"
