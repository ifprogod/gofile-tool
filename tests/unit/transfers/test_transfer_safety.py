"""Failure-oriented contracts for source descriptors, throttling and refresh."""

import hashlib
import os
import threading
import time
from unittest.mock import Mock

import pytest

from gofile_tool import Gofile, GofileError
from gofile_tool.filesystem import source
from gofile_tool.transfers.limiter import BandwidthLimiter
from gofile_tool.transfers.refresh import refresh_link
from gofile_tool.transfers.upload_stream import GuardedEncoder
from tests.support.http import Response, network


@pytest.mark.parametrize("rate", [-1, float("nan"), float("inf"), "bad"])
def test_limiter_input(rate):
    with pytest.raises(GofileError):
        BandwidthLimiter(rate)


def test_limiter_big_chunk_and_shared_budget():
    clock = [0.0]

    def sleep(seconds):
        clock[0] += seconds

    limiter = BandwidthLimiter(1024, clock=lambda: clock[0], sleep=sleep)
    limiter.consume(65536, 1000)
    limiter.consume(1024, 1000)
    assert 65 <= clock[0] < 65.1
    limiter.consume(0, 1000)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GofileError, match="cancelled"):
        limiter.consume(10, 1000, cancel)
    with pytest.raises(GofileError, match="deadline"):
        limiter.consume(10, 0)
    assert BandwidthLimiter(0).consume(100, 0) is None


def test_cooperative_cancellation():
    event = threading.Event()
    client = Gofile(cancel_event=event)
    client.remaining(time.monotonic() + 1)
    event.set()
    with pytest.raises(GofileError) as error:
        client.remaining(time.monotonic() + 1)
    assert error.value.exit_code == 130


def test_source_guard(tmp_path, monkeypatch):
    path = tmp_path / "file"
    path.write_bytes(b"abc")
    for anchored in [source.ANCHORED, False]:
        monkeypatch.setattr(source, "ANCHORED", anchored)
        with source.open_source(path) as stream:
            old = source.identity(stream)
            assert (
                source.hashes(stream, 100, lambda end: None)["sha256"]
                == hashlib.sha256(b"abc").hexdigest()
            )
            source.unchanged(stream, old)
            stream_path = path
            stream_path.write_bytes(b"longer")
            with pytest.raises(GofileError):
                source.unchanged(stream, old)
        path.write_bytes(b"abc")
        link = tmp_path / "link"
        link.symlink_to(path)
        with pytest.raises(GofileError):
            with source.open_source(link):
                pass
        link.unlink()
    with pytest.raises(GofileError):
        with source.open_source(tmp_path / "missing"):
            pass
    with pytest.raises(GofileError):
        with source.open_source(tmp_path):
            pass


def test_source_guard_resolves_a_symlinked_ancestor(tmp_path, monkeypatch):
    """A system symlink above the parent directory (macOS `/var`, `/tmp`) is resolved once."""
    real = tmp_path / "real"
    (real / "dir").mkdir(parents=True)
    (real / "dir" / "file").write_bytes(b"abc")
    (real / "file").write_bytes(b"def")
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    for anchored in [source.ANCHORED, False]:
        monkeypatch.setattr(source, "ANCHORED", anchored)
        with source.open_source(alias / "dir" / "file") as stream:
            assert stream.read() == b"abc"
        # The parent directory itself must still be a real directory.
        with pytest.raises(GofileError):
            with source.open_source(alias / "file"):
                pass


def test_guarded_encoder_reads(tmp_path, g):
    path = tmp_path / "file"
    path.write_bytes(b"abc")
    with source.open_source(path) as stream:
        encoder = GuardedEncoder(
            {"file": ("file", stream)}, stream, source.identity(stream), g, time.monotonic() + 30
        )
        assert encoder.read(None)
        assert encoder.read(5) == b""
    with source.open_source(path) as stream:
        encoder = GuardedEncoder(
            {"file": ("file", stream)}, stream, source.identity(stream), g, time.monotonic() + 30
        )
        assert encoder.read()


def test_upload_identity_and_response(tmp_path, g, monkeypatch):
    path = tmp_path / "file"
    path.write_bytes(b"abc")
    session = network(monkeypatch, g, [])
    session.post.return_value = Response(
        payload={
            "status": "ok",
            "data": {"id": "id", "size": 3, "md5": hashlib.md5(b"abc").hexdigest()},
        }
    )
    assert g.upload(path)["verified_remote"]
    with pytest.raises(GofileError, match="plan"):
        g.upload(path, expected={})
    session.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "id", "size": 3, "md5": "0" * 32}}
    )
    with pytest.raises(GofileError, match="metadata"):
        g.upload(path)
    # A source rewritten while the request is in flight is rejected by the post-upload
    # identity check (device, inode, size, mtime, ctime), without a second full re-hash.
    session.post.return_value = Response(
        payload={
            "status": "ok",
            "data": {"id": "id", "size": 3, "md5": hashlib.md5(b"abc").hexdigest()},
        }
    )

    def _rewrite_source(*args, **kwargs):
        path.write_bytes(b"abcd")
        return session.post.return_value

    session.post.side_effect = _rewrite_source
    with pytest.raises(GofileError, match="source changed"):
        g.upload(path)
    session.post.side_effect = None
    path.write_bytes(b"abc")
    assert g.upload(path)["verified_remote"]


def test_parallel_hashes_match_reference_for_large_source(tmp_path):
    path = tmp_path / "large"
    payload = os.urandom(source.PARALLEL_HASH_MIN_BYTES + 12345)
    path.write_bytes(payload)
    with source.open_source(path) as stream:
        digest = source.hashes(stream, time.monotonic() + 60, lambda end: None)
        assert stream.tell() == 0
    assert digest == {
        "sha256": hashlib.sha256(payload).hexdigest(),
        "md5": hashlib.md5(payload, usedforsecurity=False).hexdigest(),
    }

    def _expired(end):
        raise GofileError("NETWORK_ERROR", "deadline")

    with source.open_source(path) as stream:
        with pytest.raises(GofileError, match="deadline"):
            source.hashes(stream, 0, _expired)


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "other"},
        {"type": "folder"},
        {"size": 4},
        {"md5": "0" * 32},
        {"canAccess": False},
        {"isFrozen": True},
        {"link": "http://evil.test/"},
    ],
)
def test_refresh_identity(g, metadata, changes):
    original = dict(metadata)
    fresh = dict(metadata, type="file", **{})
    fresh.update(changes)
    g.info = Mock(return_value={"data": fresh})
    with pytest.raises(GofileError):
        refresh_link(g, original, time.monotonic() + 30)


def test_refresh_once(g, metadata, monkeypatch, tmp_path):
    fresh = dict(metadata, type="file", link="https://store2.gofile.io/new")
    g.info = Mock(return_value={"data": fresh})
    assert refresh_link(g, metadata, time.monotonic() + 30) == fresh["link"]
    no_hash = dict(metadata, md5=None)
    with pytest.raises(GofileError):
        refresh_link(g, no_hash, time.monotonic() + 30)
    callback = Mock(side_effect=lambda f, end: refresh_link(g, f, end))
    network(monkeypatch, g, [Response(status=403), Response()])
    assert g._get_one(metadata, tmp_path / "ok", _refresh=callback)["ok"]
    assert callback.call_count == 1
    callback.reset_mock()
    network(monkeypatch, g, [Response(status=401), Response(status=403)])
    assert not g._get_one(metadata, tmp_path / "fail", _refresh=callback)["ok"]
    assert callback.call_count == 1


def test_download_refresh_option(g, metadata, monkeypatch, tmp_path):
    g.walk = Mock(return_value=[metadata])
    g.info = Mock(return_value={"data": dict(metadata, type="file")})
    network(monkeypatch, g, [Response(status=403), Response()])
    assert g.download("code", tmp_path, refresh_links=True)[0]["ok"]


def test_source_descriptor_survives_parent_replacement(tmp_path):
    if not source.ANCHORED:
        pytest.skip("POSIX anchored descriptor contract")
    parent = tmp_path / "parent"
    parent.mkdir()
    (parent / "file").write_bytes(b"original")
    evil = tmp_path / "other"
    evil.mkdir()
    (evil / "file").write_bytes(b"replacement")
    with source.open_source(parent / "file") as stream:
        before = source.identity(stream)
        parent.rename(tmp_path / "moved")
        parent.symlink_to(evil, target_is_directory=True)
        assert stream.read() == b"original"
        source.unchanged(stream, before)
    with pytest.raises(GofileError):
        with source.open_source(parent / "file"):
            pass


def test_mutation_during_upload_fails(tmp_path, g, monkeypatch):
    path = tmp_path / "file"
    path.write_bytes(b"abc")
    session = network(monkeypatch, g, [])

    def post(*args, **kwargs):
        path.write_bytes(b"changed")
        return Response(payload={"status": "ok", "data": {"id": "remote-id"}})

    session.post.side_effect = post
    with pytest.raises(GofileError, match="source changed"):
        g.upload(path)
    assert session.post.call_count == 1


def test_two_workers_share_one_real_bandwidth_budget():
    from concurrent.futures import ThreadPoolExecutor

    limiter = BandwidthLimiter(10000)
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(limiter.consume, 1000, start + 30) for _ in range(2)]
        for future in futures:
            future.result(timeout=31)
    assert time.monotonic() - start >= 0.19
