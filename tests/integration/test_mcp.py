"""MCP policy, tool execution and actual stdio client interoperability."""

import asyncio
import builtins
import json
import os
import sys
import threading
from pathlib import Path

import pytest

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

from gofile_tool import GofileError  # noqa: E402
from gofile_tool.integrations.mcp import execution, launcher, policy, server  # noqa: E402


class Client:
    calls = []

    def __init__(self, **kwargs):
        self.calls.append(kwargs)

    def info(self, code, **kwargs):
        assert code == "fixture"
        return {
            "data": {
                "id": code,
                "name": "safe",
                "type": "folder",
                "token": "SECRET",
                "children": {"child": {"id": "child", "name": "file", "password": "SECRET"}},
            }
        }

    def download(self, code, destination, **kwargs):
        assert code == "fixture"
        return [{"ok": True}]


def run(coro):
    return asyncio.run(coro)


def test_policy_and_journal(tmp_path, monkeypatch):
    assert policy.allowed_path(tmp_path, ".") == tmp_path
    assert policy.allowed_path(tmp_path, "a/b") == tmp_path / "a/b"
    for value in ["../escape", "/absolute", "C:\\secret", "a//b", ""]:
        with pytest.raises(GofileError):
            policy.allowed_path(tmp_path, value)
    for root in [tmp_path / "missing", Path(tmp_path.anchor)]:
        with pytest.raises(GofileError):
            policy.configured_root(root)
    (tmp_path / "link").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(GofileError):
        policy.allowed_path(tmp_path, "link")
    with monkeypatch.context() as patch:
        patch.setattr(Path, "resolve", lambda self: tmp_path.parent)
        with pytest.raises(GofileError):
            policy.allowed_path(tmp_path, "escape")
    state = tmp_path / "state.part.json"
    state.write_text(
        json.dumps(
            {
                "version": 1,
                "files": {"a": {"state": "done"}, "b": {"state": "pending"}},
                "inflight": {"kind": "upload"},
            }
        )
    )
    assert policy.journal_summary(tmp_path) == {
        "version": 1,
        "total": 2,
        "completed": 1,
        "pending": 1,
        "uncertain_mutation": True,
    }
    for bad in [
        "{",
        "[]",
        '{"version":2,"files":{}}',
        '{"version":1,"files":[]}',
        '{"version":1,"files":{"a":null}}',
        '{"version":1,"files":{"a":{"state":"unknown"}}}',
    ]:
        state.write_text(bad)
        with pytest.raises(GofileError):
            policy.journal_summary(tmp_path)
    monkeypatch.setattr(policy, "MAX_JOURNAL", 8)
    state.write_bytes(b"x" * 9)
    with pytest.raises(GofileError):
        policy.journal_summary(tmp_path)


def test_tools_policy_errors_and_results(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("fixture")
    with pytest.raises(GofileError):
        server.create_server(tmp_path, allow_network=True)
    with pytest.raises(GofileError):
        server.create_server(tmp_path, download_root=tmp_path)
    mcp = server.create_server(
        tmp_path, download_root=tmp_path, allow_network=True, token="SECRET", client_factory=Client
    )

    async def exercise():
        tools = await mcp.list_tools()
        assert len(tools) == 4
        assert all(tool.input_schema["additionalProperties"] is False for tool in tools)
        plan = await mcp.call_tool("gofile_plan_upload", {})
        assert plan.structured_content["data"]["total"] == 1
        info = await mcp.call_tool("gofile_info", {"content": "fixture"})
        assert "SECRET" not in info.model_dump_json()
        assert (await mcp.call_tool("gofile_download", {"content": "fixture"})).structured_content[
            "data"
        ]["completed"] == 1
        assert (
            await mcp.call_tool("gofile_download", {"content": "fixture", "directory": "missing"})
        ).is_error
        assert (await mcp.call_tool("gofile_job_status", {"directory": "."})).is_error
        assert (await mcp.call_tool("gofile_plan_upload", {"source": "../outside"})).is_error
        with monkeypatch.context() as patch:
            patch.setattr(Client, "download", lambda *a, **kw: [{"ok": False}])
            assert (
                await mcp.call_tool("gofile_download", {"content": "fixture"})
            ).structured_content["error"]["code"] == "PARTIAL_FAILURE"
        with monkeypatch.context() as patch:

            def explode(*a, **kw):
                raise RuntimeError("SECRET")

            patch.setattr(Client, "info", explode)
            error = await mcp.call_tool("gofile_info", {"content": "fixture"})
            assert error.is_error and "SECRET" not in error.model_dump_json()

        with monkeypatch.context() as patch:

            def browser_unavailable(*a, **kw):
                raise GofileError("WEBSITE_TOKEN_UNAVAILABLE", "private exception detail")

            patch.setattr(Client, "info", browser_unavailable)
            error = await mcp.call_tool("gofile_info", {"content": "fixture"})
            message = error.structured_content["error"]["message"]
            assert error.structured_content["error"]["code"] == "WEBSITE_TOKEN_UNAVAILABLE"
            assert "playwright install chromium" in message
            assert "private exception detail" not in message

    run(exercise())
    assert (
        execution.build_result("x" * execution.MAX_RESULT_BYTES).structured_content["error"]["code"]
        == "RESULT_TOO_LARGE"
    )


def test_concurrency_and_cancellation(tmp_path, monkeypatch):
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    cancelled = []

    def blocking(self, *a, **kw):
        started.set()
        try:
            assert release.wait(5)
            cancelled.append(self.calls[-1]["cancel_event"].is_set())
            return {"data": {"id": "fixture"}}
        finally:
            finished.set()

    monkeypatch.setattr(Client, "info", blocking)
    mcp = server.create_server(tmp_path, allow_network=True, token="SECRET", client_factory=Client)

    async def exercise():
        task = asyncio.create_task(mcp.call_tool("gofile_info", {"content": "fixture"}))
        assert await asyncio.to_thread(started.wait, 5)
        busy = await mcp.call_tool("gofile_plan_upload", {})
        assert busy.structured_content["error"]["code"] == "BUSY"
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        assert await asyncio.to_thread(finished.wait, 5)

    run(exercise())
    assert cancelled == [True]


def test_launcher(tmp_path, monkeypatch, capsys):
    class Fake:
        def run(self, transport):
            assert transport == "stdio"

    with monkeypatch.context() as patch:
        patch.setattr(server, "create_server", lambda *a, **kw: Fake())
        assert launcher.main(["--read-root", str(tmp_path)]) == 0
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    assert launcher.main(["--read-root", str(tmp_path), "--allow-network"]) == 2
    original = builtins.__import__

    def missing(name, *a, **kw):
        if name == "gofile_tool.integrations.mcp.server":
            raise ImportError("simulated missing optional dependency")
        return original(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", missing)
    assert launcher.main(["--read-root", str(tmp_path)]) == 2
    assert capsys.readouterr().out == ""


def test_actual_stdio_client(tmp_path):
    (tmp_path / "hello.txt").write_text("hello MCP")
    journal = tmp_path / "job"
    journal.mkdir()
    (journal / "state.part.json").write_text(
        json.dumps({"version": 1, "files": {}, "inflight": None})
    )

    async def exercise():
        parameters = StdioServerParameters(
            command=sys.executable,
            args=[
                "-c",
                "from gofile_tool.integrations.mcp.launcher import main; raise SystemExit(main())",
                "--read-root",
                str(tmp_path),
            ],
            env={**os.environ, "GOFILE_TOKEN": "must-not-leak"},
        )
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                initialized = await session.initialize()
                assert initialized.server_info.name == "gofile-tool"
                tools = await session.list_tools()
                assert all(
                    tool.output_schema["$id"] == "urn:gofile-tool:mcp-result:v1"
                    for tool in tools.tools
                )
                from jsonschema import Draft202012Validator

                output_validator = Draft202012Validator(tools.tools[0].output_schema)
                assert {tool.name for tool in tools.tools} == {
                    "gofile_plan_upload",
                    "gofile_job_status",
                }
                success = await session.call_tool("gofile_plan_upload", {"source": "hello.txt"})
                assert not success.is_error
                output_validator.validate(success.structured_content)
                assert (
                    await session.call_tool("gofile_job_status", {"directory": "job"})
                ).structured_content["data"]["total"] == 0
                for args in [
                    {"source": "../outside"},
                    {"max_files": 1001},
                    {"max_files": True},
                    {"token": "private-argument-secret"},
                    {"max_files": "private-argument-secret"},
                    {"source": ["private-argument-secret"]},
                    {"unexpected": {"nested": "private-argument-secret"}},
                ]:
                    failure = await session.call_tool("gofile_plan_upload", args)
                    if args == {"source": "../outside"}:
                        output_validator.validate(failure.structured_content)
                    assert failure.is_error and "must-not-leak" not in failure.model_dump_json()
                    assert "private-argument-secret" not in failure.model_dump_json()
                assert (await session.call_tool("gofile_delete", {})).is_error

    run(exercise())


def test_actual_streamable_http_endpoint(tmp_path):
    """The launcher binds the host, port, and path it was given, not the SDK defaults."""
    import socket
    import subprocess
    import time
    import urllib.error
    import urllib.request

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from gofile_tool.integrations.mcp.launcher import main; raise SystemExit(main())",
            "--read-root",
            str(tmp_path),
            "--transport",
            "streamable-http",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--path",
            "/gft",
            "--server-card",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "GOFILE_TOKEN": "must-not-leak"},
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    break
            except OSError:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise AssertionError(f"server did not start: {process.stderr.read()}") from None
                time.sleep(0.1)

        body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "gft-test", "version": "0"},
                },
            }
        ).encode()

        def post(path, **headers):
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                    **headers,
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=15) as response:
                    return response.status, response.read().decode()
            except urllib.error.HTTPError as error:
                return error.code, error.read().decode()

        status, text = post("/gft")
        assert status == 200 and "gofile-tool" in text
        assert "must-not-leak" not in text
        # The SDK default path is not mounted when the operator chose another one.
        assert post("/mcp")[0] == 404
        # A loopback bind is protected against DNS rebinding: a foreign Host or Origin is refused
        # before the request reaches the MCP application.
        assert post("/gft", Host="rebind.example")[0] == 421
        assert post("/gft", Origin="http://rebind.example")[0] == 403
        # The other loopback name a local client may use stays allowed.
        assert post("/gft", Host=f"localhost:{port}")[0] == 200

        # `--server-card` publishes the live surface at the well-known path, without a session.
        card_request = urllib.request.Request(
            f"http://127.0.0.1:{port}/.well-known/mcp/server-card.json"
        )
        with urllib.request.urlopen(card_request, timeout=15) as response:
            assert response.status == 200
            card = json.loads(response.read().decode())
        assert card["transports"][0]["url"] == f"http://127.0.0.1:{port}/gft"
        assert card["transports"][0]["authentication"] == {"type": "none"}
        assert [tool["name"] for tool in card["tools"]] == [
            "gofile_plan_upload",
            "gofile_job_status",
        ]
        assert "must-not-leak" not in json.dumps(card)
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


def test_streamable_http_bearer_auth(tmp_path):
    """With a token configured, every HTTP request must present the bearer secret."""
    import socket
    import stat
    import subprocess
    import time
    import urllib.error
    import urllib.request

    token_file = tmp_path / "http.token"
    token_file.write_text("integration-bearer\n", encoding="ascii")
    token_file.chmod(stat.S_IRUSR | stat.S_IWUSR)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from gofile_tool.integrations.mcp.launcher import main; raise SystemExit(main())",
            "--read-root",
            str(tmp_path),
            "--transport",
            "streamable-http",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--path",
            "/gft",
            "--http-token-file",
            str(token_file),
            "--server-card",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "GOFILE_TOKEN": "must-not-leak"},
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    break
            except OSError:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise AssertionError(f"server did not start: {process.stderr.read()}") from None
                time.sleep(0.1)

        body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "gft-test", "version": "0"},
                },
            }
        ).encode()

        def post(**headers):
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/gft",
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                    **headers,
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=15) as response:
                    return response.status, response.read().decode(), dict(response.headers)
            except urllib.error.HTTPError as error:
                return error.code, error.read().decode(), dict(error.headers)

        # Missing, wrong, and non-bearer credentials are refused before the MCP application.
        status, text, headers = post()
        assert status == 401
        assert "unauthorized" in text
        challenge = next(
            (value for key, value in headers.items() if key.lower() == "www-authenticate"), None
        )
        assert challenge == 'Bearer realm="gft-mcp"'
        assert "must-not-leak" not in text
        assert post(Authorization="Bearer wrong-token")[0] == 401
        assert post(Authorization="Basic integration-bearer")[0] == 401

        # The configured token completes the initialize handshake.
        status, text, _ = post(Authorization="Bearer integration-bearer")
        assert status == 200 and "gofile-tool" in text
        assert "must-not-leak" not in text

        # The public card answers a crawler with no credential, and carries no secret: it is
        # surface metadata only, while the transport itself still refuses anonymous calls.
        with urllib.request.urlopen(
            urllib.request.Request(f"http://127.0.0.1:{port}/.well-known/mcp/server-card.json"),
            timeout=15,
        ) as response:
            assert response.status == 200
            card = json.loads(response.read().decode())
        assert card["transports"][0]["authentication"] == {"type": "bearer"}
        rendered = json.dumps(card)
        assert "integration-bearer" not in rendered
        assert "must-not-leak" not in rendered
        assert str(tmp_path) not in rendered
        assert post()[0] == 401
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


def test_actual_sse_endpoint_legacy_transport(tmp_path):
    """The legacy `sse` transport binds the chosen host/port and serves the SSE stream."""
    import socket
    import subprocess
    import time

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from gofile_tool.integrations.mcp.launcher import main; raise SystemExit(main())",
            "--read-root",
            str(tmp_path),
            "--transport",
            "sse",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "GOFILE_TOKEN": "must-not-leak"},
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    break
            except OSError:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise AssertionError(f"server did not start: {process.stderr.read()}") from None
                time.sleep(0.1)
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            conn.sendall(
                b"GET /sse HTTP/1.1\r\n"
                + f"Host: 127.0.0.1:{port}\r\n".encode()
                + b"Accept: text/event-stream\r\n\r\n"
            )
            conn.settimeout(5)
            head = conn.recv(4096)
        assert head.startswith(b"HTTP/1.1 200")
        assert b"text/event-stream" in head
        assert b"must-not-leak" not in head
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
