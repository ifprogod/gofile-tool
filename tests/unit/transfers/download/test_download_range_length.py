"""A 206 body must not exceed the specific byte range it advertised."""

import pytest

from tests.support.http import Response, network, partial


@pytest.mark.parametrize("verify", [True, False])
@pytest.mark.parametrize("resume", [True, False])
def test_overlong_206_body_is_not_published(monkeypatch, tmp_path, g, metadata, verify, resume):
    metadata.pop("md5")
    if resume:
        partial(tmp_path, metadata, b"a")
        response = Response(b"bc", 206, {"Content-Range": "bytes 1-1/3"})
    else:
        response = Response(b"abc", 206, {"Content-Range": "bytes 0-0/3"})
    network(monkeypatch, g, [response])
    result = g._get_one(metadata, tmp_path, verify=verify)
    assert not result["ok"] and result["error"]["code"] == "INTEGRITY_ERROR"
    assert not (tmp_path / "test.bin").exists()


def test_partial_206_range_then_resume_succeeds(monkeypatch, tmp_path, g, metadata):
    g.retries = 1
    monkeypatch.setattr(g, "pause", lambda *args, **kwargs: None)
    session = network(
        monkeypatch,
        g,
        [
            Response(b"a", 206, {"Content-Range": "bytes 0-0/3"}),
            Response(b"bc", 206, {"Content-Range": "bytes 1-2/3"}),
        ],
    )
    result = g._get_one(metadata, tmp_path)
    assert result["ok"]
    assert session.get.call_args.kwargs["headers"]["Range"] == "bytes=1-"
    assert (tmp_path / "test.bin").read_bytes() == b"abc"


def test_overlong_second_chunk_keeps_only_accepted_partial(monkeypatch, tmp_path, g, metadata):
    metadata.pop("md5")
    response = Response(status=206, headers={"Content-Range": "bytes 0-0/3"})
    response.iter_content = lambda size: iter([b"a", b"bc"])
    network(monkeypatch, g, [response])
    result = g._get_one(metadata, tmp_path)
    assert not result["ok"] and result["error"]["code"] == "INTEGRITY_ERROR"
    assert not (tmp_path / "test.bin").exists()
    assert (tmp_path / "test.bin.part").read_bytes() == b"a"
    network(monkeypatch, g, [Response(b"bc", 206, {"Content-Range": "bytes 1-2/3"})])
    assert g._get_one(metadata, tmp_path)["ok"]
    assert (tmp_path / "test.bin").read_bytes() == b"abc"


def test_overlong_206_rejected_even_if_md5_would_match(monkeypatch, tmp_path, g, metadata):
    network(monkeypatch, g, [Response(b"abc", 206, {"Content-Range": "bytes 0-0/3"})])
    result = g._get_one(metadata, tmp_path)
    assert not result["ok"] and result["error"]["code"] == "INTEGRITY_ERROR"
    assert not (tmp_path / "test.bin").exists()
