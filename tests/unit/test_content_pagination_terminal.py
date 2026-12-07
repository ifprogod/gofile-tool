"""Terminal pagination indicators must agree with declared totals."""

import pytest

from gofile_tool import Gofile, GofileError


@pytest.mark.parametrize(
    "metadata", [{"hasNextPage": False, "totalPages": 2}, {"hasNextPage": False, "totalCount": 2}]
)
def test_terminal_flag_with_outstanding_pages_or_items_is_rejected(monkeypatch, metadata):
    client = Gofile()
    page = {
        "data": {"type": "folder", "children": {"a": {"id": "a", "type": "file", "name": "a"}}},
        "metadata": metadata,
    }
    monkeypatch.setattr(client, "info", lambda *args, **kwargs: page)
    with pytest.raises(GofileError) as error:
        client.walk("root")
    assert error.value.code == "SCHEMA_ERROR"


def test_terminal_flag_consistent_with_totals_is_accepted(monkeypatch):
    client = Gofile()
    page = {
        "data": {"type": "folder", "children": {"a": {"id": "a", "type": "file", "name": "a"}}},
        "metadata": {"hasNextPage": False, "totalPages": 1, "totalCount": 1},
    }
    monkeypatch.setattr(client, "info", lambda *args, **kwargs: page)
    assert [item["id"] for item in client.walk("root")] == ["a"]
