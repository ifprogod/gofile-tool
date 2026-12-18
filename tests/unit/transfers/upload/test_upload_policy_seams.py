"""Upload schema/integrity policies stay explicit and precede follow-up mutations."""

import ast
from pathlib import Path

import pytest

from gofile_tool import GofileError
from gofile_tool.transfers import upload


def test_upload_delegates_response_schema_and_integrity_policies():
    root = Path(__file__).resolve().parents[4]
    tree = ast.parse((root / "src/gofile_tool/transfers/upload.py").read_text())
    functions = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    helpers = {"_validated_upload_response", "_verified_upload_metadata"}
    assert helpers <= functions
    mixin = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "UploadMixin")
    calls = {
        n.func.id
        for n in ast.walk(mixin)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    assert helpers <= calls


@pytest.mark.parametrize("size,md5", [(True, None), (4, None), (1, False), (1, "f" * 32)])
def test_remote_integrity_policy_rejects_invalid_or_contradictory_values(size, md5):
    with pytest.raises(GofileError) as error:
        upload._verified_upload_metadata({"size": size, "md5": md5}, {"size": 1}, {"md5": "a" * 32})
    assert error.value.code == "INTEGRITY_ERROR"
    assert "remote file may exist" in str(error.value)


@pytest.mark.parametrize(
    "data", [{"id": True}, {"id": "x", "downloadPage": False}, {"id": "x", "code": []}]
)
def test_response_policy_rejects_invalid_identifiers_or_links(data):
    with pytest.raises(GofileError) as error:
        upload._validated_upload_response({"data": data})
    assert error.value.code == "SCHEMA_ERROR"
    assert "remote file may exist" in str(error.value)


def test_valid_policies_preserve_payload_identity_and_case_insensitive_checksum():
    data = {"id": "x", "size": 1, "md5": "A" * 32, "code": "abc"}
    result, page, code = upload._validated_upload_response({"data": data})
    assert result is data and page is None and code == "abc"
    assert upload._verified_upload_metadata(result, {"size": 1}, {"md5": "a" * 32}) is True


@pytest.mark.parametrize(
    "raw,expected",
    [
        (123, 123),
        (12.9, 12),
        (0, 0),
        ({"bytes": 5}, 0),
        ("999", 0),
        (True, 0),
        (-5, 0),
        (float("nan"), 0),
        (None, 0),
    ],
)
def test_telemetry_size_coercion_never_raises(raw, expected):
    """Malformed server sizes cannot raise before the structured integrity check."""
    assert upload._telemetry_bytes(raw) == expected
