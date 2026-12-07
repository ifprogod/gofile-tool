"""Server-controlled child IDs must be validated before hashing or recursion."""

import pytest

from gofile_tool import Gofile, GofileError


@pytest.mark.parametrize("child_id", [["x"], {"x": 1}, 123, True, "", None])
@pytest.mark.parametrize("kind", ["file", "folder"])
def test_walk_rejects_nonstring_child_ids_as_schema_errors(monkeypatch, child_id, kind):
    client = Gofile()
    response = {
        "data": {
            "type": "folder",
            "children": {"entry": {"id": child_id, "type": kind, "name": "entry"}},
        }
    }
    monkeypatch.setattr(client, "info", lambda *a, **kw: response)
    with pytest.raises(GofileError) as error:
        client.walk("root")
    assert error.value.code == "SCHEMA_ERROR"
