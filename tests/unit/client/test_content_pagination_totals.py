"""Page and item totals must not disagree about whether enumeration is complete."""

import pytest

from gofile_tool import Gofile, GofileError


@pytest.mark.parametrize(
    ("metadata", "children_count"),
    [
        ({"totalPages": 1, "totalCount": 2}, None),
        ({"totalPages": 2, "totalCount": 1}, None),
        ({"totalPages": 1}, 2),
        ({"totalPages": 2}, 1),
    ],
)
def test_conflicting_totals_without_next_flag_are_rejected(monkeypatch, metadata, children_count):
    client = Gofile()
    data = {"type": "folder", "children": {"a": {"id": "a", "type": "file", "name": "a"}}}
    if children_count is not None:
        data["childrenCount"] = children_count
    monkeypatch.setattr(
        client, "info", lambda *args, **kwargs: {"data": data, "metadata": metadata}
    )
    with pytest.raises(GofileError) as error:
        client.walk("root")
    assert error.value.code == "SCHEMA_ERROR"


def test_consistent_totals_without_next_flag_preserve_both_pages(monkeypatch):
    client = Gofile()

    def info(code, *, page, **kwargs):
        return {
            "data": {
                "type": "folder",
                "children": {str(page): {"id": str(page), "type": "file", "name": str(page)}},
            },
            "metadata": {"totalPages": 2, "totalCount": 2},
        }

    monkeypatch.setattr(client, "info", info)
    assert [item["id"] for item in client.walk("root")] == ["1", "2"]
