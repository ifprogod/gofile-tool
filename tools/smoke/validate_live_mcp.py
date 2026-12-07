#!/usr/bin/env python3
"""Opt-in real MCP client roundtrip using a fresh owned Gofile fixture only."""

import argparse
import asyncio
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from gofile_tool import Gofile, GofileError, __version__
from gofile_tool.filesystem.paths import normalize_code


async def exercise(root: Path, token: str, folder: str, payload: bytes) -> dict[str, object]:
    parameters = StdioServerParameters(
        command=sys.executable,
        args=[
            "-c",
            "from gofile_tool.integrations.mcp.launcher import main; raise SystemExit(main())",
            "--read-root",
            str(root / "source"),
            "--download-root",
            str(root / "download"),
            "--allow-network",
        ],
        env={**os.environ, "GOFILE_TOKEN": token},
    )
    async with stdio_client(parameters) as (read, write), ClientSession(read, write) as session:
        initialized = await session.initialize()
        tools = await session.list_tools()
        plan = await session.call_tool("gofile_plan_upload", {})
        info = await session.call_tool("gofile_info", {"content": folder})
        download = await session.call_tool("gofile_download", {"content": folder})
        denied = await session.call_tool(
            "gofile_download", {"content": folder, "directory": "../escape"}
        )
        actual = root / "download/probe.txt"
        matched = (
            actual.exists()
            and hashlib.sha256(actual.read_bytes()).digest() == hashlib.sha256(payload).digest()
        )
        replies = [plan, info, download, denied]
        redacted = all(token not in reply.model_dump_json() for reply in replies)
        return {
            "protocol": initialized.protocol_version,
            "server": initialized.server_info.name,
            "tools": [tool.name for tool in tools.tools],
            "plan_ok": not plan.is_error,
            "info_ok": not info.is_error,
            "download_ok": not download.is_error,
            "download_error": download.structured_content if download.is_error else None,
            "path_escape_denied": denied.is_error,
            "roundtrip_sha256_match": matched,
            "token_absent_from_responses": redacted,
            "ok": all(not reply.is_error for reply in replies[:3])
            and denied.is_error
            and matched
            and redacted,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-remote-mutations", required=True, action="store_true")
    parser.add_argument("--output", default="reports/mcp-validation/live.json")
    args = parser.parse_args()
    client = Gofile(timeout=15, deadline=90, retries=0)
    folder = None
    report = {
        "version": __version__,
        "scope": "LIVE SDK-owned seed and cleanup; real MCP stdio client info/download",
        "ok": False,
    }
    cache = Path(".cache/mcp-live").resolve()
    cache.mkdir(parents=True, exist_ok=True)
    try:
        client.new_account()
        root = client.root
        if not root:
            account_id = normalize_code(client.request("GET", "/accounts/getid")["data"]["id"])
            root = client.request("GET", f"/accounts/{account_id}")["data"]["rootFolder"]
        root = normalize_code(root)
        folder = client.request(
            "POST",
            "/contents/createFolder",
            json={"parentFolderId": root, "folderName": "GFT-MCP-owned-smoke", "public": False},
        )["data"]["id"]
        with tempfile.TemporaryDirectory(dir=cache) as temporary:
            local = Path(temporary)
            (local / "source").mkdir()
            (local / "download").mkdir()
            payload = b"Harmless GFT MCP owned fixture; remove after verification.\n"
            source = local / "source/probe.txt"
            source.write_bytes(payload)
            client.upload(source, folder_id=folder)
            if not client.token:
                raise GofileError("AUTH_REQUIRED", "Fixture account returned no token")
            report.update(
                asyncio.run(
                    asyncio.wait_for(exercise(local, client.token, folder, payload), timeout=180)
                )
            )
    except GofileError as error:
        report["error"] = {"code": error.code}
    except Exception as error:
        report["error"] = {"type": type(error).__name__}
    finally:
        if folder:
            try:
                report["cleanup"] = client.delete(folder)["status"] == "ok"
            except GofileError as error:
                report["cleanup_error"] = {"code": error.code}
        report["ok"] = report["ok"] and report.get("cleanup", False)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
