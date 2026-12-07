"""A partial with no usable remote ID must never be reused as another file."""

import pytest

from tests.support.http import Response, network, partial


def source_b_response(*args, **kwargs):
    if "Range" in kwargs["headers"]:
        return Response(b"yz", 206, {"Content-Range": "bytes 1-2/3"})
    return Response(b"xyz")


@pytest.mark.parametrize("identifier", [None, "", "   ", 123, True, [], {}])
def test_unidentified_existing_partial_is_not_resumed(
    monkeypatch, tmp_path, g, metadata, identifier
):
    metadata.update(id=identifier, md5=None)
    partial(tmp_path, metadata, b"X")
    session = network(monkeypatch, g, [])
    session.get.side_effect = source_b_response
    result = g._get_one(metadata, tmp_path)
    assert result["ok"]
    assert "Range" not in session.get.call_args.kwargs["headers"]
    assert (tmp_path / "test.bin").read_bytes() == b"xyz"


def test_unidentified_partial_is_not_resumed_after_retry(monkeypatch, tmp_path, g, metadata):
    metadata.update(id=None, md5=None)
    g.retries = 1
    monkeypatch.setattr(g, "pause", lambda *args, **kwargs: None)
    session = network(monkeypatch, g, [])
    calls = []

    def get(*args, **kwargs):
        calls.append(kwargs["headers"])
        if len(calls) == 1:
            return Response(b"X")
        return source_b_response(*args, **kwargs)

    session.get.side_effect = get
    result = g._get_one(metadata, tmp_path)
    assert result["ok"]
    assert len(calls) == 2 and "Range" not in calls[1]
    assert (tmp_path / "test.bin").read_bytes() == b"xyz"
