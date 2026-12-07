"""Falsey and unused upload link fields must not evade schema checks."""

from unittest.mock import Mock

import pytest

from gofile_tool import GofileError
from tests.support.http import Response, network


@pytest.mark.parametrize(
    "key,value",
    [
        ("downloadPage", 0),
        ("downloadPage", False),
        ("downloadPage", []),
        ("downloadPage", {}),
        ("code", 0),
        ("code", False),
        ("code", []),
        ("code", {}),
    ],
)
def test_invalid_falsey_link_metadata_rejected_before_followup(
    tmp_path, monkeypatch, g, key, value
):
    source = tmp_path / "source"
    source.write_bytes(b"abc")
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "file-id", key: value}}
    )
    set_public = Mock()
    monkeypatch.setattr(g, "set_public", set_public)
    with pytest.raises(GofileError) as error:
        g.upload(source, public=True)
    assert error.value.code == "SCHEMA_ERROR"
    assert "remote" in str(error.value).lower()
    set_public.assert_not_called()
    assert session.post.call_count == 1


def test_invalid_code_rejected_even_when_download_page_is_present(tmp_path, monkeypatch, g):
    source = tmp_path / "source"
    source.write_bytes(b"abc")
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={
            "status": "ok",
            "data": {"id": "file-id", "downloadPage": "https://gofile.io/d/abc", "code": ["bad"]},
        }
    )
    with pytest.raises(GofileError) as error:
        g.upload(source)
    assert error.value.code == "SCHEMA_ERROR"


@pytest.mark.parametrize("value", [None, ""])
def test_empty_link_fields_remain_optional(tmp_path, monkeypatch, g, value):
    source = tmp_path / "source"
    source.write_bytes(b"abc")
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "file-id", "downloadPage": value, "code": value}}
    )
    assert "link" not in g.upload(source)
