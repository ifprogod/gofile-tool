"""`--replace`: temp-name upload, verify, delete old records, rename — in that order."""

from __future__ import annotations

import hashlib
from unittest.mock import Mock

import pytest

from gofile_tool import core
from gofile_tool.errors import GofileError
from gofile_tool.transfers import upload as upload_mod
from tests.support.http import Response, network

TOKEN = "owner-token-not-a-real-secret"
SOURCE_BYTES = b"abc"
SOURCE_MD5 = hashlib.md5(SOURCE_BYTES).hexdigest()


def _client() -> core.Gofile:
    # auth_mode="api" keeps website-token minting offline in tests.
    return core.Gofile(token=TOKEN, retries=0, auth_mode="api")


def _listing(children: dict) -> Response:
    return Response(payload={"status": "ok", "data": {"type": "folder", "children": children}})


def _child(cid: str, name: str, kind: str = "file") -> dict:
    return {"id": cid, "name": name, "type": kind}


def _upload_payload(
    cid: str = "new-id", *, md5: str | None = SOURCE_MD5, name: str = "temp"
) -> Response:
    data: dict = {"id": cid, "size": len(SOURCE_BYTES), "name": name}
    if md5 is not None:
        data["md5"] = md5
    return Response(payload={"status": "ok", "data": data})


def _source(tmp_path):
    f = tmp_path / "source.bin"
    f.write_bytes(SOURCE_BYTES)
    return f


def test_replace_swaps_same_name_file_after_verified_upload(tmp_path, monkeypatch):
    g = _client()
    s = network(monkeypatch, g, [])
    s.post.return_value = _upload_payload()
    s.request.side_effect = [
        _listing({"old": _child("old", "source.bin")}),
        Response(payload={"status": "ok", "data": {}}),  # delete
        Response(payload={"status": "ok", "data": {}}),  # rename
    ]
    out = g.upload(str(_source(tmp_path)), folder_id="folder1", replace=True)
    assert out["ok"] and out["file_id"] == "new-id"
    assert out["name"] == "source.bin"
    assert out["replaced"] == 1
    # Order: listing first, then the POST, then delete(old), then rename(new).
    calls = s.request.call_args_list
    assert calls[0].args[0] == "GET" and calls[0].args[1].endswith("/contents/folder1")
    assert calls[1].args[0] == "DELETE" and calls[1].args[1].endswith("/contents")
    assert calls[1].kwargs["json"]["contentsId"] == "old"
    assert calls[2].args[0] == "PUT" and calls[2].args[1].endswith("/contents/new-id/update")
    assert s.request.call_args_list[2].kwargs["json"]["attributeValue"] == "source.bin"


def test_replace_without_name_conflict_is_a_plain_upload(tmp_path, monkeypatch):
    g = _client()
    s = network(monkeypatch, g, [])
    s.post.return_value = _upload_payload(name="source.bin")
    s.request.side_effect = [_listing({})]
    out = g.upload(str(_source(tmp_path)), folder_id="folder1", replace=True)
    assert out["ok"] and out["name"] == "source.bin"
    assert "replaced" not in out
    assert s.request.call_count == 1  # listing only; no delete, no rename


def test_replace_keeps_old_copy_when_upload_does_not_verify(tmp_path, monkeypatch):
    g = _client()
    s = network(monkeypatch, g, [])
    s.post.return_value = _upload_payload(md5=None)  # absent checksum => unverified
    s.request.side_effect = [
        _listing({"old": _child("old", "source.bin")}),
        Response(payload={"status": "ok", "data": {}}),  # temp cleanup delete
    ]
    with pytest.raises(GofileError) as error:
        g.upload(str(_source(tmp_path)), folder_id="folder1", replace=True)
    assert error.value.code == "INTEGRITY_ERROR"
    assert "was kept" in str(error.value)
    # Only the temp upload was deleted; the old record was never touched.
    assert s.request.call_args_list[1].kwargs["json"]["contentsId"] == "new-id"


def test_replace_reports_temp_name_when_delete_fails(tmp_path, monkeypatch):
    g = _client()
    s = network(monkeypatch, g, [])
    s.post.return_value = _upload_payload()
    s.request.side_effect = [
        _listing({"old": _child("old", "source.bin")}),
        GofileError("NETWORK_ERROR", "delete failed"),  # delete raises
    ]
    with pytest.raises(GofileError) as error:
        g.upload(str(_source(tmp_path)), folder_id="folder1", replace=True)
    assert error.value.code == "NETWORK_ERROR"
    message = str(error.value)
    assert "new-id" in message and "source.bin" in message and "may still exist" in message


def test_replace_reports_recovery_step_when_rename_fails(tmp_path, monkeypatch):
    g = _client()
    s = network(monkeypatch, g, [])
    s.post.return_value = _upload_payload()
    s.request.side_effect = [
        _listing({"old": _child("old", "source.bin")}),
        Response(payload={"status": "ok", "data": {}}),  # delete ok
        GofileError("NETWORK_ERROR", "rename failed"),
    ]
    with pytest.raises(GofileError) as error:
        g.upload(str(_source(tmp_path)), folder_id="folder1", replace=True)
    assert error.value.code == "NETWORK_ERROR"
    message = str(error.value)
    assert "previous copy was deleted" in message and "rename it" in message


def test_replace_requires_folder_id(tmp_path):
    g = _client()
    with pytest.raises(GofileError) as error:
        g.upload(str(_source(tmp_path)), replace=True)
    assert error.value.code == "INVALID_INPUT"
    assert "--folder-id" in str(error.value)


def test_replace_requires_owner_token(tmp_path, monkeypatch):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    guest = core.Gofile(token=None, retries=0, auth_mode="api")
    with pytest.raises(GofileError) as error:
        guest.upload(str(_source(tmp_path)), folder_id="folder1", replace=True)
    assert error.value.code == "AUTH_REQUIRED"


def test_replace_rejects_non_folder_target(tmp_path, monkeypatch):
    g = _client()
    s = network(monkeypatch, g, [])
    s.request.side_effect = [
        Response(payload={"status": "ok", "data": {"type": "file", "children": {}}})
    ]
    with pytest.raises(GofileError) as error:
        g.upload(str(_source(tmp_path)), folder_id="file-id", replace=True)
    assert error.value.code == "INVALID_INPUT"
    assert "must be a folder" in str(error.value)


@pytest.mark.parametrize(
    "children",
    [
        ["nope"],  # children is not a mapping
        {"x": "not-a-dict"},  # a child entry is not a mapping
        {"x": {"name": "no-id", "type": "file"}},  # a child entry has no usable id
    ],
)
def test_replace_rejects_malformed_listing(tmp_path, monkeypatch, children):
    g = _client()
    s = network(monkeypatch, g, [])
    s.request.side_effect = [
        Response(payload={"status": "ok", "data": {"type": "folder", "children": children}})
    ]
    with pytest.raises(GofileError) as error:
        g.upload(str(_source(tmp_path)), folder_id="folder1", replace=True)
    assert error.value.code == "SCHEMA_ERROR"


def test_replace_keeps_old_copy_and_reports_temp_when_cleanup_also_fails(tmp_path, monkeypatch):
    g = _client()
    s = network(monkeypatch, g, [])
    s.post.return_value = _upload_payload(md5=None)
    s.request.side_effect = [
        _listing({"old": _child("old", "source.bin")}),
        GofileError("NETWORK_ERROR", "cleanup delete failed"),
    ]
    with pytest.raises(GofileError) as error:
        g.upload(str(_source(tmp_path)), folder_id="folder1", replace=True)
    assert error.value.code == "INTEGRITY_ERROR"
    message = str(error.value)
    assert "was kept" in message and "could not be removed" in message and "new-id" in message


def test_replace_paginates_until_a_short_page(tmp_path, monkeypatch):
    g = _client()
    s = network(monkeypatch, g, [])
    s.post.return_value = _upload_payload()
    # page 1 is a full page of 100 with one same-name match; page 2 is short
    # with the second match, so the scan must continue instead of stopping early.
    page1 = {f"c{i}": _child(f"c{i}", f"other{i}.bin") for i in range(99)}
    page1["hit1"] = _child("hit1", "source.bin")
    page2 = {"hit2": _child("hit2", "source.bin"), "tail": _child("tail", "z.bin")}
    s.request.side_effect = [
        _listing(page1),
        _listing(page2),
        Response(payload={"status": "ok", "data": {}}),  # delete both
        Response(payload={"status": "ok", "data": {}}),  # rename
    ]
    out = g.upload(str(_source(tmp_path)), folder_id="folder1", replace=True)
    assert out["replaced"] == 2
    deleted = s.request.call_args_list[2].kwargs["json"]["contentsId"]
    assert deleted == "hit1,hit2"


def test_replace_pagination_stalls_and_safety_cap(tmp_path, monkeypatch):
    g = _client()
    s = network(monkeypatch, g, [])
    full = {f"c{i}": _child(f"c{i}", f"other{i}.bin") for i in range(100)}
    # Same full page twice => no fresh ids => progress error.
    s.request.side_effect = [_listing(dict(full)), _listing(dict(full))]
    with pytest.raises(GofileError) as error:
        g.upload(str(_source(tmp_path)), folder_id="folder1", replace=True)
    assert error.value.code == "SCHEMA_ERROR"
    assert "no progress" in str(error.value)

    g2 = _client()
    s2 = network(monkeypatch, g2, [])
    monkeypatch.setattr(upload_mod, "MAX_PAGES", 1)
    s2.request.side_effect = [_listing(dict(full))]
    with pytest.raises(GofileError) as error:
        g2.upload(str(_source(tmp_path)), folder_id="folder1", replace=True)
    assert error.value.code == "SCHEMA_ERROR"
    assert "safety limit" in str(error.value)


def test_cli_recursive_replace_rejected_before_remote_calls():
    from gofile_tool.cli.commands import execute
    from gofile_tool.cli.parser import build_parser

    client = Mock()
    client.token = "synthetic-owner"
    args = build_parser().parse_args(["upload", "synthetic-source", "--recursive", "--replace"])
    with pytest.raises(GofileError) as error:
        execute(client, args, None, {})
    assert error.value.code == "INVALID_INPUT"
    client.upload_tree.assert_not_called()
    client.upload.assert_not_called()


def test_cli_single_replace_flag_reaches_upload(tmp_path, monkeypatch):
    from gofile_tool.cli.commands import execute
    from gofile_tool.cli.parser import build_parser

    client = Mock()
    client.token = "synthetic-owner"
    client.upload.return_value = {"ok": True, "file_id": "f1", "name": "source.bin"}
    source = _source(tmp_path)
    args = build_parser().parse_args(["upload", str(source), "--replace"])
    out = execute(client, args, None, {})
    assert out["ok"]
    assert client.upload.call_args.kwargs["replace"] is True
    client.upload_tree.assert_not_called()
