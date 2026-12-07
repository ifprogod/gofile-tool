"""A returned size must not contradict the uploaded source, even without MD5."""

from unittest.mock import Mock

import pytest

from gofile_tool import GofileError
from tests.support.http import Response, network


@pytest.mark.parametrize(
    ("content", "remote_size"),
    [(b"", False), (b"x", True), (b"abcd", 4.0), (b"abcd", "4"), (b"abcd", -1), (b"abcd", 5)],
)
def test_upload_rejects_invalid_or_mismatching_size_without_checksum(
    tmp_path, monkeypatch, g, content, remote_size
):
    source = tmp_path / "source"
    source.write_bytes(content)
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "file-id", "size": remote_size}}
    )
    set_public = Mock()
    monkeypatch.setattr(g, "set_public", set_public)
    with pytest.raises(GofileError) as error:
        g.upload(source, public=True)
    assert error.value.code == "INTEGRITY_ERROR"
    assert "remote" in str(error.value).lower()
    set_public.assert_not_called()
    assert session.post.call_count == 1


@pytest.mark.parametrize("remote_size", [None, 0])
def test_upload_accepts_missing_or_correct_size_without_checksum(
    tmp_path, monkeypatch, g, remote_size
):
    source = tmp_path / "empty"
    source.write_bytes(b"")
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "file-id", "size": remote_size}}
    )
    assert g.upload(source)["verified_remote"] is False
