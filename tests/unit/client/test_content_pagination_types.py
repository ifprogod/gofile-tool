"""Malformed pagination metadata must not silently look like a terminal page."""

import pytest

from gofile_tool import Gofile, GofileError


@pytest.mark.parametrize("metadata", [False, 0, "", [], "unexpected"])
def test_nonmapping_metadata_is_rejected_even_when_falsey(monkeypatch, metadata):
    client = Gofile()
    page = {"data": {"type": "folder", "children": {}}, "metadata": metadata}
    monkeypatch.setattr(client, "info", lambda *args, **kwargs: page)
    with pytest.raises(GofileError) as error:
        client.walk("root")
    assert error.value.code == "SCHEMA_ERROR"


@pytest.mark.parametrize(
    "metadata",
    [
        {"hasNextPage": "true"},
        {"hasNextPage": 1},
        {"hasNextPage": []},
        {"totalPages": "2"},
        {"totalPages": 2.0},
        {"totalPages": -1},
        {"totalCount": "2"},
        {"totalCount": 2.0},
        {"totalCount": -1},
    ],
)
def test_invalid_pagination_fields_are_rejected(monkeypatch, metadata):
    client = Gofile()
    page = {
        "data": {"type": "folder", "children": {"a": {"id": "a", "type": "file", "name": "a"}}},
        "metadata": metadata,
    }
    monkeypatch.setattr(client, "info", lambda *args, **kwargs: page)
    with pytest.raises(GofileError) as error:
        client.walk("root")
    assert error.value.code == "SCHEMA_ERROR"


@pytest.mark.parametrize(
    "metadata", [None, {}, {"hasNextPage": None, "totalPages": None, "totalCount": None}]
)
def test_absent_or_null_metadata_remains_legacy_compatible(monkeypatch, metadata):
    client = Gofile()
    page = {"data": {"type": "folder", "children": {}}, "metadata": metadata}
    monkeypatch.setattr(client, "info", lambda *args, **kwargs: page)
    assert client.walk("root") == []


@pytest.mark.parametrize("count", [False, "2", 2.0, -1])
def test_invalid_legacy_children_count_is_rejected(monkeypatch, count):
    client = Gofile()
    page = {"data": {"type": "folder", "children": {}, "childrenCount": count}}
    monkeypatch.setattr(client, "info", lambda *args, **kwargs: page)
    with pytest.raises(GofileError) as error:
        client.walk("root")
    assert error.value.code == "SCHEMA_ERROR"


def test_zero_page_count_remains_valid_for_empty_legacy_folder(monkeypatch):
    client = Gofile()
    page = {"data": {"type": "folder", "children": {}}, "metadata": {"totalPages": 0}}
    monkeypatch.setattr(client, "info", lambda *args, **kwargs: page)
    assert client.walk("root") == []
