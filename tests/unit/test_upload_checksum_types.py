"""Upload verification must not coerce untrusted checksums into valid identities."""

from unittest.mock import Mock

import pytest

from gofile_tool import GofileError
from tests.support.http import Response, network

# This real four-byte source has an MD5 containing only decimal digits.
SOURCE = bytes.fromhex("ebc9c100")
MD5 = "14731440319619342048888680384043"


@pytest.mark.parametrize("checksum", [int(MD5), 0, False, [], {}])
def test_upload_rejects_nonstring_checksum_before_followup_mutation(
    tmp_path, monkeypatch, g, checksum
):
    source = tmp_path / "source"
    source.write_bytes(SOURCE)
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "file-id", "size": len(SOURCE), "md5": checksum}}
    )
    set_public = Mock()
    monkeypatch.setattr(g, "set_public", set_public)
    with pytest.raises(GofileError) as error:
        g.upload(source, public=True)
    assert error.value.code == "INTEGRITY_ERROR"
    assert "remote" in str(error.value).lower()
    set_public.assert_not_called()
    assert session.post.call_count == 1


def test_upload_verifies_real_decimal_digit_string_checksum(tmp_path, monkeypatch, g):
    source = tmp_path / "source"
    source.write_bytes(SOURCE)
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "file-id", "size": len(SOURCE), "md5": MD5}}
    )
    assert g.upload(source)["verified_remote"] is True


@pytest.mark.parametrize("checksum", [None, ""])
def test_absent_or_empty_checksum_remains_unverified(tmp_path, monkeypatch, g, checksum):
    source = tmp_path / "source"
    source.write_bytes(SOURCE)
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "file-id", "size": len(SOURCE), "md5": checksum}}
    )
    assert g.upload(source)["verified_remote"] is False
