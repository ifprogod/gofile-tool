"""A successful remote mutation must not be reported with malformed metadata."""

import pytest

from gofile_tool import GofileError
from tests.support.http import Response, network


@pytest.mark.parametrize("identifier", [True, 1, ["x"], {"x": 1}, " "])
def test_upload_rejects_invalid_nonempty_id(monkeypatch, tmp_path, g, identifier):
    source = tmp_path / "file"
    source.write_bytes(b"abc")
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(payload={"status": "ok", "data": {"id": identifier}})
    with pytest.raises(GofileError) as error:
        g.upload(source)
    assert error.value.code == "SCHEMA_ERROR"
    assert "remote" in str(error.value).lower()
    assert session.post.call_count == 1


@pytest.mark.parametrize(
    "key,value", [("code", 123), ("code", ["x"]), ("downloadPage", ["x"]), ("downloadPage", True)]
)
def test_upload_rejects_invalid_link_metadata(monkeypatch, tmp_path, g, key, value):
    source = tmp_path / "file"
    source.write_bytes(b"abc")
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "file-id", key: value}}
    )
    with pytest.raises(GofileError) as error:
        g.upload(source)
    assert error.value.code == "SCHEMA_ERROR"
    assert "remote" in str(error.value).lower()
    assert session.post.call_count == 1


def test_upload_accepts_valid_code_and_missing_optional_links(monkeypatch, tmp_path, g):
    source = tmp_path / "file"
    source.write_bytes(b"abc")
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "file-id", "code": "abc123"}}
    )
    assert g.upload(source)["link"] == "https://gofile.io/d/abc123"
    session.post.return_value = Response(payload={"status": "ok", "data": {"id": "file-id"}})
    assert "link" not in g.upload(source)


def test_malformed_response_does_not_start_followup_public_mutation(monkeypatch, tmp_path, g):
    from unittest.mock import Mock

    source = tmp_path / "file"
    source.write_bytes(b"abc")
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "file-id", "code": ["bad"]}}
    )
    set_public = Mock()
    monkeypatch.setattr(g, "set_public", set_public)
    with pytest.raises(GofileError) as error:
        g.upload(source, public=True)
    assert error.value.code == "SCHEMA_ERROR"
    assert "remote" in str(error.value).lower()
    set_public.assert_not_called()
    assert session.post.call_count == 1
