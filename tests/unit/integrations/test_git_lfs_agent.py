"""Git LFS custom-transfer agent: config snippet, upload/download sessions, shards, failures."""

from __future__ import annotations

import hashlib
import io
import json
import time
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.integrations import git_lfs
from tests.support.gateway import FakeResp, GatewayClient


def test_git_lfs_config_snippet() -> None:
    snippet = git_lfs.git_lfs_config_snippet("abc123", remote="origin")
    assert snippet["agent"] == "gofile"
    assert snippet["folder_id"] == "abc123"
    assert any("lfsurl" in cmd for cmd in snippet["commands"])
    with pytest.raises(GofileError):
        git_lfs.git_lfs_config_snippet("bad code!")


def test_git_lfs_agent_upload_download_session(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"lfs object payload"
    oid = hashlib.sha256(payload).hexdigest()
    src = tmp_path / "payload.bin"
    src.write_bytes(payload)

    out = io.StringIO()
    requests_in = [
        {"event": "init"},
        {"event": "upload", "oid": oid, "size": len(payload), "path": str(src)},
        {"event": "terminate"},
    ]
    in_stream = io.StringIO("\n".join(json.dumps(r) for r in requests_in) + "\n")
    stats = git_lfs.run_git_lfs_agent(lambda: client, "root1", in_stream, out)
    assert stats["uploads"] == 1 and stats["errors"] == 0
    lines = [json.loads(line) for line in out.getvalue().splitlines() if line]
    assert lines[0] == {}
    assert any(item.get("event") == "complete" and item.get("oid") == oid for item in lines)

    # The uploaded object lives under the `<oid[:2]>` shard folder.
    shard = next(
        key
        for key, entry in client.folders["root1"]["children"].items()
        if entry["name"] == oid[:2]
    )
    assert any(str(e["name"]) == oid for e in client.folders[shard]["children"].values())

    # Download the object back.
    out2 = io.StringIO()
    in2 = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "download", "oid": oid, "size": len(payload)})
        + "\n"
        + json.dumps({"event": "terminate"})
        + "\n"
    )
    stats2 = git_lfs.run_git_lfs_agent(
        lambda: client, "root1", in2, out2, staging_dir=tmp_path / "stage"
    )
    assert stats2["downloads"] == 1 and stats2["errors"] == 0
    lines2 = [json.loads(line) for line in out2.getvalue().splitlines() if line]
    done = next(item for item in lines2 if item.get("event") == "complete")
    assert done["path"].endswith(oid)
    assert Path(done["path"]).read_bytes() == payload


def test_git_lfs_agent_error_paths(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"payload"
    oid = hashlib.sha256(payload).hexdigest()
    src = tmp_path / "payload.bin"
    src.write_bytes(payload)

    # A failing init aborts the session.
    def _bad_factory() -> Any:
        raise RuntimeError("no credentials")

    out = io.StringIO()
    stats = git_lfs.run_git_lfs_agent(
        _bad_factory, "root1", io.StringIO(json.dumps({"event": "init"}) + "\n"), out
    )
    assert stats["errors"] == 1
    assert json.loads(out.getvalue().splitlines()[0])["error"]["code"] == 1

    # An upload before init is rejected.
    out2 = io.StringIO()
    stats2 = git_lfs.run_git_lfs_agent(
        lambda: client,
        "root1",
        io.StringIO(json.dumps({"event": "upload", "oid": oid, "size": 7}) + "\n"),
        out2,
    )
    assert stats2["errors"] == 1
    assert json.loads(out2.getvalue().splitlines()[0])["error"]["code"] == 2

    # A mismatching oid is rejected.
    out3 = io.StringIO()
    in3 = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "upload", "oid": "0" * 64, "size": 7, "path": str(src)})
        + "\n"
    )
    stats3 = git_lfs.run_git_lfs_agent(lambda: client, "root1", in3, out3)
    assert stats3["errors"] == 1
    assert json.loads(out3.getvalue().splitlines()[-1])["error"]["code"] == 2

    # A download for a missing object is rejected.
    out4 = io.StringIO()
    in4 = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "download", "oid": oid, "size": len(payload)})
        + "\n"
    )
    stats4 = git_lfs.run_git_lfs_agent(lambda: client, "root1", in4, out4)
    assert stats4["errors"] == 1

    # An unsupported event is reported.
    out5 = io.StringIO()
    stats5 = git_lfs.run_git_lfs_agent(
        lambda: client, "root1", io.StringIO(json.dumps({"event": "bogus"}) + "\n"), out5
    )
    assert stats5["errors"] == 1
    assert json.loads(out5.getvalue().splitlines()[0])["error"]["code"] == 3

    # Blank lines are ignored.
    out6 = io.StringIO()
    stats6 = git_lfs.run_git_lfs_agent(lambda: client, "root1", io.StringIO("\n\n"), out6)
    assert stats6["errors"] == 0 and stats6["uploads"] == 0

    # F114: valid JSON that is not an object must be INVALID_INPUT, not INTERNAL_ERROR.
    for scalar_line in ("[1, 2, 3]\n", "null\n", '"a string"\n', "42\n"):
        with pytest.raises(GofileError) as excinfo:
            git_lfs.run_git_lfs_agent(
                lambda: client, "root1", io.StringIO(scalar_line), io.StringIO()
            )
        assert excinfo.value.code == "INVALID_INPUT", scalar_line


def test_git_lfs_reupload_and_shard_reuse(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"lfs payload"
    oid = hashlib.sha256(payload).hexdigest()
    src = tmp_path / "payload.bin"
    src.write_bytes(payload)

    def _session(*events: dict[str, Any]) -> tuple[io.StringIO, dict[str, int]]:
        out = io.StringIO()
        stream = io.StringIO("\n".join(json.dumps(e) for e in events) + "\n")
        stats = git_lfs.run_git_lfs_agent(lambda: client, "root1", stream, out)
        return out, stats

    # First upload creates the shard folder and stores the object.
    _out1, stats1 = _session(
        {"event": "init"},
        {"event": "upload", "oid": oid, "size": len(payload), "path": str(src)},
    )
    assert stats1["uploads"] == 1

    # A second upload of the same object reuses the existing shard and object.
    before = len(client.folders["root1"]["children"])
    _out2, stats2 = _session(
        {"event": "init"},
        {"event": "upload", "oid": oid, "size": len(payload), "path": str(src)},
    )
    assert stats2["uploads"] == 1
    assert len(client.folders["root1"]["children"]) == before

    # An upload whose declared oid is not hexadecimal is rejected.
    _out3, stats3 = _session(
        {"event": "init"},
        {"event": "upload", "oid": "NOT-HEX", "size": len(payload), "path": str(src)},
    )
    assert stats3["errors"] == 1

    # A download before init is rejected.
    _out4, stats4 = _session({"event": "download", "oid": oid, "size": len(payload)})
    assert stats4["errors"] == 1

    # A download with an invalid oid is rejected.
    _out5, stats5 = _session(
        {"event": "init"},
        {"event": "download", "oid": "NOT-HEX", "size": 1},
    )
    assert stats5["errors"] == 1


def test_git_lfs_download_failures(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"lfs payload"
    oid = hashlib.sha256(payload).hexdigest()
    src = tmp_path / "payload.bin"
    src.write_bytes(payload)

    out = io.StringIO()
    stream = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "upload", "oid": oid, "size": len(payload), "path": str(src)})
        + "\n"
    )
    git_lfs.run_git_lfs_agent(lambda: client, "root1", stream, out)
    obj_link = next(iter(client.http_blobs))

    def _run(hook: Any) -> tuple[io.StringIO, dict[str, int]]:
        client.get_hook = hook
        out2 = io.StringIO()
        stream2 = io.StringIO(
            json.dumps({"event": "init"})
            + "\n"
            + json.dumps({"event": "download", "oid": oid, "size": len(payload)})
            + "\n"
        )
        stats = git_lfs.run_git_lfs_agent(
            lambda: client, "root1", stream2, out2, staging_dir=tmp_path / "stage2"
        )
        client.get_hook = None
        return out2, stats

    # A non-200 response is a network error.
    _o, stats = _run(lambda u, h, kw: FakeResp(500, b"", {}) if u == obj_link else None)
    assert stats["errors"] == 1

    # A truncated payload fails the SHA-256 verification.
    _o, stats = _run(
        lambda u, h, kw: (
            FakeResp(200, b"short", {}, chunks=[b"", b"short"]) if u == obj_link else None
        )
    )
    assert stats["errors"] == 1


def test_git_lfs_shard_without_object(tmp_path: Path) -> None:
    client = GatewayClient()
    client.folders["root1"]["children"]["ab"] = {"id": "ab", "name": "ab", "type": "folder"}
    client.folders["ab"] = {"id": "ab", "name": "ab", "type": "folder", "children": {}}
    oid = hashlib.sha256(b"x").hexdigest()
    out = io.StringIO()
    stream = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "download", "oid": oid, "size": 1})
        + "\n"
    )
    stats = git_lfs.run_git_lfs_agent(lambda: client, "root1", stream, out)
    assert stats["errors"] == 1


def test_git_lfs_prefix_folder_reuse(tmp_path: Path) -> None:
    client = GatewayClient()
    client.folders["root1"]["children"]["shard"] = {
        "id": "shard",
        "name": "ab",
        "type": "folder",
    }
    client.folders["shard"] = {"id": "shard", "name": "ab", "type": "folder", "children": {}}
    end = time.monotonic() + 5
    assert git_lfs._ensure_prefix_folder(client, "root1", "ab", end) == "shard"
    created = git_lfs._ensure_prefix_folder(client, "root1", "cd", end)
    assert created != "root1"
    assert client.folders[created]["name"] == "cd"


def test_git_lfs_shard_without_object_and_existing_shard_upload(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"lfs payload"
    oid = hashlib.sha256(payload).hexdigest()
    prefix = oid[:2]
    src = tmp_path / "payload.bin"
    src.write_bytes(payload)

    client.folders["root1"]["children"]["shard"] = {
        "id": "shard",
        "name": prefix,
        "type": "folder",
    }
    client.folders["shard"] = {"id": "shard", "name": prefix, "type": "folder", "children": {}}
    foreign = {
        "id": "foreign",
        "name": "other",
        "type": "file",
        "size": 1,
        "link": "https://store1.gofile.io/download/foreign/other",
    }
    client.folders["shard"]["children"]["foreign"] = foreign
    client.files_by_id["foreign"] = foreign

    # A download for a missing object inside an existing shard reports an error.
    out = io.StringIO()
    stream = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "download", "oid": oid, "size": len(payload)})
        + "\n"
    )
    stats = git_lfs.run_git_lfs_agent(lambda: client, "root1", stream, out)
    assert stats["errors"] == 1

    # An upload reuses the existing shard folder instead of creating a new one.
    out2 = io.StringIO()
    stream2 = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "upload", "oid": oid, "size": len(payload), "path": str(src)})
        + "\n"
    )
    stats2 = git_lfs.run_git_lfs_agent(lambda: client, "root1", stream2, out2)
    assert stats2["uploads"] == 1 and stats2["errors"] == 0
    assert any(str(e["name"]) == oid for e in client.folders["shard"]["children"].values())
