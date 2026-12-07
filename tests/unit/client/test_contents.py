from unittest.mock import Mock

import pytest

from gofile_tool import core
from gofile_tool.errors import GofileError
from tests.support.http import Response, network


def test_owner_token_required():
    g = core.Gofile()
    g.token = None
    with pytest.raises(GofileError):
        g.delete("abc")


def test_public_propagates_parent_failure(monkeypatch, g):
    call = Mock(side_effect=GofileError("ACCESS_DENIED", "no"))
    monkeypatch.setattr(g, "request", call)
    with pytest.raises(GofileError):
        g.set_public("child", parent_id="parent")
    assert call.call_count == 1


def test_access_gate(monkeypatch, g):
    monkeypatch.setattr(
        g, "request", lambda *a, **k: {"status": "ok", "data": {"canAccess": False}}
    )
    with pytest.raises(GofileError):
        g.info("abc")


def test_walk_error_not_empty(monkeypatch, g):
    monkeypatch.setattr(g, "info", Mock(side_effect=GofileError("NOT_FOUND", "missing")))
    with pytest.raises(GofileError):
        g.walk("abc")


def test_pagination(monkeypatch, g):
    calls = []

    def info(cid, page=1, **kw):
        calls.append(page)
        return {
            "data": {
                "type": "folder",
                "children": {str(page): {"id": str(page), "type": "file", "name": str(page)}},
            },
            "metadata": {"totalPages": 2},
        }

    monkeypatch.setattr(g, "info", info)
    assert len(g.walk("folder")) == 2
    assert calls == [1, 2]


def test_cycle(monkeypatch, g):
    monkeypatch.setattr(
        g,
        "info",
        lambda *a, **k: {
            "data": {
                "type": "folder",
                "children": {"a": {"id": "folder", "type": "folder", "name": "a"}},
            }
        },
    )
    with pytest.raises(GofileError):
        g.walk("folder")


def test_delete_nested_failure(monkeypatch, g):
    monkeypatch.setattr(
        g,
        "request",
        lambda *a, **k: {"status": "ok", "data": {"abc": {"status": "error-notOwner"}}},
    )
    with pytest.raises(GofileError) as e:
        g.delete("abc")
    assert e.value.code == "PARTIAL_FAILURE"


def test_pagination_inconsistent_empty(monkeypatch, g):
    monkeypatch.setattr(
        g,
        "info",
        lambda *a, **k: {
            "data": {"type": "folder", "children": {}},
            "metadata": {"totalCount": 2, "hasNextPage": True},
        },
    )
    with pytest.raises(GofileError):
        g.walk("abc")


def test_upload_public_partial_failure_keeps_file_id(tmp_path, monkeypatch, g):
    f = tmp_path / "source"
    f.write_bytes(b"abc")
    s = network(monkeypatch, g, [])
    s.post.return_value = Response(payload={"status": "ok", "data": {"id": "abc", "size": 3}})
    monkeypatch.setattr(g, "set_public", Mock(side_effect=GofileError("ACCESS_DENIED", "denied")))
    result = g.upload(str(f), public=True)
    assert result["ok"] is False and result["file_id"] == "abc"


@pytest.mark.parametrize(
    "page,page_size",
    [
        (True, 100),
        (1.0, 100),
        ("1", 100),
        (None, 100),
        (1, False),
        (1, 100.0),
        (1, "100"),
        (1, None),
    ],
)
def test_info_rejects_noninteger_pagination_without_network(monkeypatch, g, page, page_size):
    request = Mock()
    monkeypatch.setattr(g, "request", request)
    with pytest.raises(GofileError) as error:
        g.info("fixture", page=page, page_size=page_size)
    assert error.value.code == "INVALID_INPUT"
    request.assert_not_called()
