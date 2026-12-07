"""Adversarial persisted partials and completed-upload metadata; offline fixtures only."""

import json

import pytest

from tests.security.test_resume_preflight import completed_job, edit_ledger, resume_error
from tests.support.http import Response, network, partial


@pytest.mark.parametrize("edit", [{"id": "other"}, {"size": 9}, {"md5": "0" * 32}, {"size": 3.0}])
def test_mismatched_or_malformed_partial_identity_restarts(
    tmp_path, monkeypatch, g, metadata, edit
):
    partial(tmp_path, metadata, b"a")
    identity = {k: metadata[k] for k in ("id", "size", "md5")}
    identity.update(edit)
    (tmp_path / "test.bin.part.json").write_text(json.dumps(identity))
    session = network(monkeypatch, g, [Response()])
    assert g._get_one(metadata, tmp_path)["ok"]
    assert "Range" not in session.get.call_args.kwargs["headers"]
    assert (tmp_path / "test.bin").read_bytes() == b"abc"


@pytest.mark.parametrize("payload", ["[]", "null", "{}", "{broken"])
def test_corrupt_partial_identity_restarts(tmp_path, monkeypatch, g, metadata, payload):
    partial(tmp_path, metadata, b"a")
    (tmp_path / "test.bin.part.json").write_text(payload)
    session = network(monkeypatch, g, [Response()])
    assert g._get_one(metadata, tmp_path)["ok"]
    assert "Range" not in session.get.call_args.kwargs["headers"]


@pytest.mark.parametrize(
    "edit",
    [
        {"id": "other"},
        {"type": "folder"},
        {"size": True},
        {"size": 1.0},
        {"size": 2},
        {"md5": "wrong"},
        {"canAccess": False},
        {"isFrozen": True},
    ],
)
def test_completed_upload_is_not_reused_without_remote_proof(tmp_path, edit):
    client, root, directory, remote = completed_job(tmp_path)
    remote.update(edit)
    before = edit_ledger(directory, lambda state: None)
    assert resume_error(client, root, directory) == "INTEGRITY_ERROR"
    client.request.assert_not_called()
    client.upload.assert_not_called()
    assert (directory / "state.part.json").read_bytes() == before


@pytest.mark.parametrize(
    "header,payload,prefix,success",
    [
        ("bytes 1-3/3", b"bc", b"a", False),
        ("bytes 1-1/3", b"bc", b"a", False),
        ("bytes 2-2/3", b"c", b"ab", True),
        (None, b"bc", b"a", False),
    ],
)
def test_exact_partial_range_boundaries(
    tmp_path, monkeypatch, g, metadata, header, payload, prefix, success
):
    partial(tmp_path, metadata, prefix)
    network(
        monkeypatch,
        g,
        [Response(payload, 206, {} if header is None else {"Content-Range": header})],
    )
    result = g._get_one(metadata, tmp_path)
    assert result["ok"] is success
    if not success:
        assert result["error"]["code"] == "INTEGRITY_ERROR"
        assert not (tmp_path / "test.bin").exists()


def test_oversized_partial_reset_before_range_request(tmp_path, monkeypatch, g, metadata):
    partial(tmp_path, metadata, b"abcd")
    session = network(monkeypatch, g, [Response()])
    assert g._get_one(metadata, tmp_path)["ok"]
    assert "Range" not in session.get.call_args.kwargs["headers"]


def test_invalid_416_discards_partial_even_without_retry(tmp_path, monkeypatch, g, metadata):
    partial(tmp_path, metadata, b"a")
    network(monkeypatch, g, [Response(status=416)])
    result = g._get_one(metadata, tmp_path)
    assert result["error"]["code"] == "INTEGRITY_ERROR"
    assert not (tmp_path / "test.bin.part").exists()


@pytest.mark.parametrize(
    "status,code", [(429, "RATE_LIMIT"), (500, "NETWORK_ERROR"), (503, "NETWORK_ERROR")]
)
def test_retryable_http_errors_keep_classification(
    tmp_path, monkeypatch, g, metadata, status, code
):
    network(monkeypatch, g, [Response(status=status)])
    result = g._get_one(metadata, tmp_path)
    assert result["error"]["code"] == code
    assert result["error"]["retryable"] is True
    assert result["error"]["http_status"] == status


def test_valid_multilevel_directory_history_can_resume(tmp_path):
    client, root, directory, _ = completed_job(tmp_path, "nested/inner")
    assert client.upload_tree(root, "dest", directory, resume=True)["failed"] == 0
    client.request.assert_not_called()
    client.upload.assert_not_called()
