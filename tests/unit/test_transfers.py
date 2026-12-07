import requests

from tests.support.http import Response, network, partial


def test_resume_200_restarts(monkeypatch, tmp_path, g, metadata):
    partial(tmp_path, metadata, b"a")
    s = network(monkeypatch, g, [Response()])
    r = g._get_one(metadata, tmp_path)
    assert r["ok"]
    assert (tmp_path / "test.bin").read_bytes() == b"abc"
    assert s.get.call_args.kwargs["headers"]["Range"] == "bytes=1-"


def test_resume_206(monkeypatch, tmp_path, g, metadata):
    partial(tmp_path, metadata, b"a")
    network(monkeypatch, g, [Response(b"bc", 206, {"Content-Range": "bytes 1-2/3"})])
    assert g._get_one(metadata, tmp_path)["ok"]
    assert (tmp_path / "test.bin").read_bytes() == b"abc"


def test_wrong_content_range(monkeypatch, tmp_path, g, metadata):
    partial(tmp_path, metadata, b"a")
    network(monkeypatch, g, [Response(b"bc", 206, {"Content-Range": "bytes 0-1/3"})])
    assert not g._get_one(metadata, tmp_path)["ok"]
    assert not (tmp_path / "test.bin").exists()


def test_md5_failure_not_committed(monkeypatch, tmp_path, g, metadata):
    network(monkeypatch, g, [Response(b"bad")])
    r = g._get_one(metadata, tmp_path)
    assert not r["ok"]
    assert r["error"]["code"] == "INTEGRITY_ERROR"
    assert not (tmp_path / "test.bin").exists()


def test_truncated(monkeypatch, tmp_path, g, metadata):
    network(monkeypatch, g, [Response(b"a")])
    assert not g._get_one(metadata, tmp_path)["ok"]
    assert (tmp_path / "test.bin.part").read_bytes() == b"a"
    assert not (tmp_path / "test.bin").exists()


def test_complete_partial_no_network(monkeypatch, tmp_path, g, metadata):
    partial(tmp_path, metadata, b"abc")
    s = network(monkeypatch, g, [])
    assert g._get_one(metadata, tmp_path)["ok"]
    s.get.assert_not_called()


def test_unknown_partial_restarts(monkeypatch, tmp_path, g, metadata):
    (tmp_path / "test.bin.part").write_bytes(b"xyz")
    s = network(monkeypatch, g, [Response()])
    assert g._get_one(metadata, tmp_path)["ok"]
    assert "Range" not in s.get.call_args.kwargs["headers"]


def test_oversized_response(monkeypatch, tmp_path, g, metadata):
    network(monkeypatch, g, [Response(b"abcd")])
    assert not g._get_one(metadata, tmp_path)["ok"]
    assert not (tmp_path / "test.bin").exists()


def test_existing_bad_destination_not_overwritten(monkeypatch, tmp_path, g, metadata):
    (tmp_path / "test.bin").write_bytes(b"old")
    s = network(monkeypatch, g, [])
    assert not g._get_one(metadata, tmp_path)["ok"]
    s.get.assert_not_called()
    assert (tmp_path / "test.bin").read_bytes() == b"old"


def test_existing_valid_skipped(monkeypatch, tmp_path, g, metadata):
    (tmp_path / "test.bin").write_bytes(b"abc")
    s = network(monkeypatch, g, [])
    assert g._get_one(metadata, tmp_path)["skipped"]
    s.get.assert_not_called()


def test_bad_md5_schema(g, metadata, tmp_path):
    metadata["md5"] = "abc"
    assert g._get_one(metadata, tmp_path)["error"]["code"] == "SCHEMA_ERROR"


def test_no_verify_explicit(monkeypatch, tmp_path, g, metadata):
    metadata["md5"] = "bad"
    network(monkeypatch, g, [Response()])
    assert g._get_one(metadata, tmp_path, verify=False)["ok"]


def test_missing_md5_warning(monkeypatch, tmp_path, g, metadata):
    metadata.pop("md5")
    network(monkeypatch, g, [Response()])
    r = g._get_one(metadata, tmp_path)
    assert r["ok"] and r["warnings"]


def test_redirect_untrusted(monkeypatch, tmp_path, g, metadata):
    s = network(monkeypatch, g, [Response(status=302, headers={"Location": "https://evil.test/a"})])
    assert not g._get_one(metadata, tmp_path)["ok"]
    assert s.get.call_count == 1


def test_416_reset_and_retry(monkeypatch, tmp_path, g, metadata):
    g.retries = 1
    partial(tmp_path, metadata, b"a")
    network(monkeypatch, g, [Response(status=416), Response()])
    monkeypatch.setattr(g, "pause", lambda *a, **k: None)
    assert g._get_one(metadata, tmp_path)["ok"]


def test_network_error_structured(monkeypatch, tmp_path, g, metadata):
    network(monkeypatch, g, [Response(requests.ConnectionError())])
    r = g._get_one(metadata, tmp_path)
    assert not r["ok"] and r["error"]["code"] == "NETWORK_ERROR"
