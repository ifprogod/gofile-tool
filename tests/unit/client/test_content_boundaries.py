"""Malformed metadata and traversal termination contracts."""

import pytest

from gofile_tool import Gofile
from gofile_tool.api import contents
from gofile_tool.errors import GofileError


def folder(children=None, metadata=None):
    return {
        "data": {"type": "folder", "children": {} if children is None else children},
        "metadata": metadata or {},
    }


def file_item(i="x"):
    return {"id": i, "type": "file", "name": i, "size": 0}


@pytest.mark.parametrize(
    "response",
    [
        folder([]),
        folder({"a": {}}),
        folder({"a": {"id": "a", "name": "a", "type": "unknown"}}),
        folder(metadata=["bad"]),
    ],
)
def test_bad_folder_shapes(monkeypatch, response):
    client = Gofile()
    monkeypatch.setattr(client, "info", lambda *a, **kw: response)
    with pytest.raises(GofileError):
        client.walk("root")


def test_recursive_folder_and_duplicate_child(monkeypatch):
    client = Gofile()

    def info(cid, **kw):
        if cid == "root":
            return folder({"x": {"id": "child", "type": "folder", "name": "child"}})
        return folder({"a": file_item(), "duplicate": file_item()})

    monkeypatch.setattr(client, "info", info)
    result = client.walk("root")
    assert len(result) == 1 and result[0]["_parts"] == ["child"]


def test_depth_guard(monkeypatch):
    monkeypatch.setattr(contents.content, "MAX_DEPTH", 0)
    client = Gofile()
    monkeypatch.setattr(
        client,
        "info",
        lambda *a, **kw: folder({"x": {"id": "child", "type": "folder", "name": "child"}}),
    )
    with pytest.raises(GofileError, match="nesting"):
        client.walk("root")


def test_page_limit_and_no_progress(monkeypatch):
    client = Gofile()
    monkeypatch.setattr(
        client, "info", lambda *a, **kw: folder({"a": file_item()}, {"hasNextPage": True})
    )
    with pytest.raises(GofileError, match="no progress"):
        client.walk("root")
    monkeypatch.setattr(contents.content, "MAX_PAGES", 1)
    with pytest.raises(GofileError, match="safety limit"):
        client.walk("root")


@pytest.mark.parametrize(
    "metadata", [{"hasNextPage": False}, {"totalCount": 0}, {"totalPages": 1}, {}]
)
def test_empty_terminal_pages(monkeypatch, metadata):
    client = Gofile()
    monkeypatch.setattr(client, "info", lambda *a, **kw: folder(metadata=metadata))
    assert client.walk("root") == []


def test_owner_operations_need_ids():
    client = Gofile(token="test-owner")
    with pytest.raises(GofileError):
        client.delete()
    with pytest.raises(GofileError):
        client.set_public()
