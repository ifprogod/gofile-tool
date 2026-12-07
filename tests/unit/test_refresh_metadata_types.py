"""Link refresh must reject malformed identifiers and checksum metadata safely."""

from unittest.mock import Mock

import pytest

from gofile_tool import GofileError
from gofile_tool.transfers.refresh import refresh_link
from tests.support.http import Response, network


@pytest.mark.parametrize(
    "change",
    [
        {"id": None},
        {"id": []},
        {"id": ""},
        {"id": "  "},
        {"size": None},
        {"size": True},
        {"size": -1},
        {"md5": 123},
        {"md5": ["bad"]},
        {"md5": "bad"},
        {"md5": ""},
    ],
)
def test_refresh_rejects_unusable_original_identity_before_metadata_request(g, metadata, change):
    original = dict(metadata, **change)
    g.info = Mock(return_value={"data": dict(metadata, type="file")})
    with pytest.raises(GofileError) as error:
        refresh_link(g, original, 100)
    assert error.value.code == "INTEGRITY_ERROR"
    g.info.assert_not_called()


def test_refresh_rejects_boolean_fresh_size_equal_to_one(g, metadata):
    original = dict(metadata, size=1)
    fresh = dict(original, type="file", size=True)
    g.info = Mock(return_value={"data": fresh})
    with pytest.raises(GofileError) as error:
        refresh_link(g, original, 100)
    assert error.value.code == "INTEGRITY_ERROR"


def test_refresh_rejects_numeric_fresh_md5_that_stringifies_to_original(g, metadata):
    checksum = "1" * 32
    original = dict(metadata, md5=checksum)
    fresh = dict(original, type="file", md5=int(checksum))
    g.info = Mock(return_value={"data": fresh})
    with pytest.raises(GofileError) as error:
        refresh_link(g, original, 100)
    assert error.value.code == "INTEGRITY_ERROR"


@pytest.mark.parametrize("change,verify", [({"id": None}, True), ({"md5": 123}, False)])
def test_download_refresh_returns_structured_error_for_bad_identity(
    monkeypatch, tmp_path, g, metadata, change, verify
):
    metadata.update(change)
    g.info = Mock(return_value={"data": dict(metadata, type="file")})
    network(monkeypatch, g, [Response(status=403)])
    result = g._get_one(
        metadata, tmp_path, verify=verify, _refresh=lambda f, end: refresh_link(g, f, end)
    )
    assert not result["ok"] and result["error"]["code"] == "INTEGRITY_ERROR"
    assert not (tmp_path / "test.bin").exists()


def test_refresh_accepts_uppercase_original_md5(g, metadata):
    original = dict(metadata, md5=metadata["md5"].upper())
    fresh = dict(metadata, type="file")
    g.info = Mock(return_value={"data": fresh})
    assert refresh_link(g, original, 100) == fresh["link"]
