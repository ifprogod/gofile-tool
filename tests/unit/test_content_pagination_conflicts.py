"""Contradictory pagination must not silently return a partial file list."""

import pytest

from gofile_tool import Gofile, GofileError


@pytest.mark.parametrize(
    "metadata",
    [
        {"hasNextPage": True, "totalPages": 1},
        {"hasNextPage": True, "totalCount": 1},
        {"totalPages": True},
        {"totalPages": False},
        {"totalCount": True},
        {"totalCount": False},
    ],
)
def test_conflicting_or_boolean_pagination_is_schema_error(monkeypatch, metadata):
    client = Gofile()
    page = {
        "data": {
            "type": "folder",
            "children": {"a": {"id": "a", "type": "file", "name": "a", "size": 0}},
        },
        "metadata": metadata,
    }
    monkeypatch.setattr(client, "info", lambda *a, **kw: page)
    with pytest.raises(GofileError) as error:
        client.walk("root")
    assert error.value.code == "SCHEMA_ERROR"


def test_consistent_has_next_with_counts_preserves_both_pages(monkeypatch):
    client = Gofile()

    def info(code, *, page, **kwargs):
        return {
            "data": {
                "type": "folder",
                "children": {
                    str(page): {"id": str(page), "type": "file", "name": str(page), "size": 0}
                },
            },
            "metadata": {"hasNextPage": page == 1, "totalPages": 2, "totalCount": 2},
        }

    monkeypatch.setattr(client, "info", info)
    assert [item["id"] for item in client.walk("root")] == ["1", "2"]


def test_empty_page_with_next_and_exhausted_counts_is_not_terminal(monkeypatch):
    client = Gofile()
    page = {
        "data": {"type": "folder", "children": {}},
        "metadata": {"hasNextPage": True, "totalCount": 0},
    }
    monkeypatch.setattr(client, "info", lambda *a, **kw: page)
    with pytest.raises(GofileError) as error:
        client.walk("root")
    assert error.value.code == "SCHEMA_ERROR"
