"""Partial files can disappear while another process manipulates the directory."""

from gofile_tool.filesystem.store import SafeStore
from tests.support.http import Response, network, partial


def test_partial_disappearing_after_manifest_read_restarts(monkeypatch, tmp_path, g, metadata):
    partial(tmp_path, metadata, b"a")
    original = SafeStore.read_manifest

    def read_and_remove(store):
        value = original(store)
        (tmp_path / "test.bin.part").unlink()
        return value

    monkeypatch.setattr(SafeStore, "read_manifest", read_and_remove)
    session = network(monkeypatch, g, [Response()])
    result = g._get_one(metadata, tmp_path)
    assert result["ok"]
    assert "Range" not in session.get.call_args.kwargs["headers"]
    assert (tmp_path / "test.bin").read_bytes() == b"abc"


def test_oversized_partial_with_matching_manifest_restarts(monkeypatch, tmp_path, g, metadata):
    partial(tmp_path, metadata, b"abcd")
    session = network(monkeypatch, g, [Response()])
    result = g._get_one(metadata, tmp_path)
    assert result["ok"]
    assert "Range" not in session.get.call_args.kwargs["headers"]
    assert (tmp_path / "test.bin").read_bytes() == b"abc"
