"""Provider checksum metadata is untrusted JSON, not necessarily a string."""

import pytest

from tests.support.http import Response, network


@pytest.mark.parametrize("md5", [0, False, [], {}, True, 12345678901234567890123456789012])
def test_verify_rejects_nonstring_md5_before_existing_file_or_network(
    monkeypatch, tmp_path, g, metadata, md5
):
    metadata["md5"] = md5
    (tmp_path / "test.bin").write_bytes(b"abc")
    session = network(monkeypatch, g, [Response()])
    result = g._get_one(metadata, tmp_path)
    assert not result["ok"] and result["error"]["code"] == "SCHEMA_ERROR"
    assert (tmp_path / "test.bin").read_bytes() == b"abc"
    session.get.assert_not_called()


def test_no_verify_keeps_size_only_behavior_for_nonstring_md5(monkeypatch, tmp_path, g, metadata):
    metadata["md5"] = 12345678901234567890123456789012
    network(monkeypatch, g, [Response()])
    result = g._get_one(metadata, tmp_path, verify=False)
    assert result["ok"] and result["md5_ok"] is None


def test_empty_checksum_remains_missing_with_warning(monkeypatch, tmp_path, g, metadata):
    metadata["md5"] = ""
    network(monkeypatch, g, [Response()])
    result = g._get_one(metadata, tmp_path)
    assert result["ok"] and result["md5_ok"] is None and result["warnings"]


def test_uppercase_checksum_remains_valid(monkeypatch, tmp_path, g, metadata):
    metadata["md5"] = metadata["md5"].upper()
    network(monkeypatch, g, [Response()])
    assert g._get_one(metadata, tmp_path)["md5_ok"] is True
