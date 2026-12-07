"""Regression tests for the transfer audit findings (R-02…R-04, N-05…N-09)."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import requests

from gofile_tool import Gofile
from gofile_tool.errors import GofileError
from gofile_tool.transfers import archive, pack, stream_io, sync
from tests.support.http import Response, network
from tests.unit.transfers.test_transfer_engines import (
    DirectUnpackClient,
    InMemoryGofileRepoClient,
)

OK_PAYLOAD = {"status": "ok", "data": {"id": "abc", "size": 3, "name": "source"}}


@pytest.fixture
def source(tmp_path: Any) -> Any:
    path = tmp_path / "source"
    path.write_bytes(b"abc")
    return path


def _drain_post(session: Any, responses: list[Any], bodies: list[bytes]) -> None:
    queue = list(responses)

    def post(url: str, **kw: Any) -> Any:
        bodies.append(b"".join(iter(lambda: kw["data"].read(65536), b"")))
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    session.post.side_effect = post


def test_upload_replays_only_provably_uncommitted_failures(
    monkeypatch: pytest.MonkeyPatch, source: Any, g: Any
) -> None:
    s = network(monkeypatch, g, [])
    paused: list[tuple[int, str | None]] = []
    g.pause = lambda attempt, end, retry_after=None: paused.append((attempt, retry_after))
    g.retries = 2
    bodies: list[bytes] = []

    # 1) A retryable rejection from the service: the request never committed.
    _drain_post(
        s,
        [Response(status=503, payload={"status": "error-server"}), Response(payload=OK_PAYLOAD)],
        bodies,
    )
    out = g.upload(str(source))
    assert out["ok"] is True and len(bodies) == 2
    assert all(b"abc" in body for body in bodies)
    assert paused == [(0, None)]

    # 2) A connect-phase timeout means nothing was sent.
    bodies.clear()
    _drain_post(s, [requests.ConnectTimeout("connect"), Response(payload=OK_PAYLOAD)], bodies)
    assert g.upload(str(source))["ok"] is True and len(bodies) == 2

    # 3) A rate limit is replayed and keeps its own code once the budget is spent.
    bodies.clear()
    paused.clear()
    _drain_post(s, [Response(status=429, payload={"status": "error-rateLimit"})] * 3, bodies)
    with pytest.raises(GofileError) as exc:
        g.upload(str(source))
    assert exc.value.code == "RATE_LIMIT" and len(bodies) == 3
    assert "gave up after 3 attempt(s)" in str(exc.value)
    assert paused == [(0, None), (1, None)]

    # 4) An ambiguous failure after bytes were sent is never replayed.
    bodies.clear()
    _drain_post(s, [requests.ReadTimeout("read")], bodies)
    with pytest.raises(GofileError) as exc2:
        g.upload(str(source))
    assert exc2.value.code == "NETWORK_ERROR" and len(bodies) == 1
    assert "No automatic replay was attempted" in str(exc2.value)

    # 5) Non-retryable rejections fail immediately.
    bodies.clear()
    _drain_post(s, [Response(status=403, payload={"status": "error-wrongToken"})], bodies)
    with pytest.raises(GofileError) as exc3:
        g.upload(str(source))
    assert exc3.value.code == "ACCESS_DENIED" and len(bodies) == 1

    # 6) Without a retry budget a retryable rejection is final.
    g.retries = 0
    bodies.clear()
    _drain_post(s, [Response(status=500, payload={"status": "error-server"})], bodies)
    with pytest.raises(GofileError) as exc4:
        g.upload(str(source))
    assert exc4.value.code == "NETWORK_ERROR" and len(bodies) == 1


class _StreamSession:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.bodies: list[bytes] = []

    def __enter__(self) -> "_StreamSession":
        return self

    def __exit__(self, *a: object) -> None:
        pass

    def post(self, url: str, data: Any, headers: dict[str, str], **kw: Any) -> Any:
        self.bodies.append(b"".join(data))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def get(self, url: str, **kw: Any) -> Any:
        return self.responses.pop(0)


class _UpResp:
    status_code = 200
    headers: dict[str, str] = {}

    def __enter__(self) -> "_UpResp":
        return self

    def __exit__(self, *a: object) -> None:
        pass

    def json(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "data": {
                "id": "streamFid",
                "name": "a.bin",
                "size": 3,
                "md5": "900150983cd24fb0d6963f7d28e17f72",
            },
        }


class _DownResp:
    status_code = 200
    headers: dict[str, str] = {}

    def __init__(self, exc: BaseException | None = None) -> None:
        self.exc = exc

    def __enter__(self) -> "_DownResp":
        return self

    def __exit__(self, *a: object) -> None:
        pass

    def iter_content(self, chunk_size: int = 1048576) -> Any:
        yield b"a"
        if self.exc is not None:
            raise self.exc
        yield b"bc"


def _stream_client(monkeypatch: pytest.MonkeyPatch, session: _StreamSession) -> Gofile:
    client = Gofile(token="owner-tok", auth_mode="api")
    monkeypatch.setattr(client, "session", lambda: session)
    client.pause = lambda attempt, end, retry_after=None: None  # type: ignore[method-assign]
    return client


def test_stream_upload_replays_seekable_sources_only(monkeypatch: pytest.MonkeyPatch) -> None:
    flaky = _StreamSession([Response(status=503, payload={"status": "error-server"}), _UpResp()])
    client = _stream_client(monkeypatch, flaky)
    client.retries = 2
    res = stream_io.stream_upload(client, io.BytesIO(b"abc"), "a.bin")
    assert res["ok"] is True and len(flaky.bodies) == 2
    assert all(b"abc" in body for body in flaky.bodies)

    class Pipe(io.RawIOBase):
        def __init__(self) -> None:
            super().__init__()
            self.sent = False

        def readable(self) -> bool:
            return True

        def seekable(self) -> bool:
            return False

        def read(self, size: int = -1) -> bytes:
            if self.sent:
                return b""
            self.sent = True
            return b"abc"

    limited = _StreamSession([Response(status=503, payload={"status": "error-server"})])
    pipe_client = _stream_client(monkeypatch, limited)
    pipe_client.retries = 2
    with pytest.raises(GofileError) as exc:
        stream_io.stream_upload(pipe_client, Pipe(), "a.bin")
    assert exc.value.code == "NETWORK_ERROR" and len(limited.bodies) == 1
    assert "gave up after 1 attempt(s)" in str(exc.value)

    never = _StreamSession([requests.ConnectTimeout("connect")])
    never_client = _stream_client(monkeypatch, never)
    never_client.retries = 0
    with pytest.raises(GofileError) as exc2:
        stream_io.stream_upload(never_client, io.BytesIO(b"abc"), "a.bin")
    assert exc2.value.code == "NETWORK_ERROR" and len(never.bodies) == 1

    unknown = _StreamSession([requests.ReadTimeout("read")])
    unknown_client = _stream_client(monkeypatch, unknown)
    unknown_client.retries = 2
    with pytest.raises(GofileError, match="No automatic replay was attempted"):
        stream_io.stream_upload(unknown_client, io.BytesIO(b"abc"), "a.bin")
    assert len(unknown.bodies) == 1

    denied = _StreamSession([Response(status=403, payload={"status": "error-wrongToken"})])
    denied_client = _stream_client(monkeypatch, denied)
    denied_client.retries = 2
    with pytest.raises(GofileError) as exc3:
        stream_io.stream_upload(denied_client, io.BytesIO(b"abc"), "a.bin")
    assert exc3.value.code == "ACCESS_DENIED" and len(denied.bodies) == 1


def test_stream_download_read_timeout_is_a_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _stream_client(monkeypatch, _StreamSession([]))
    client.walk = lambda code, **kw: [  # type: ignore[method-assign]
        {
            "id": "f",
            "name": "a.bin",
            "size": 3,
            "md5": "900150983cd24fb0d6963f7d28e17f72",
            "link": "https://store1.gofile.io/download/web/f/a.bin",
            "canAccess": True,
        }
    ]
    monkeypatch.setattr(
        client, "session", lambda: _StreamSession([_DownResp(requests.ReadTimeout("read"))])
    )
    with pytest.raises(GofileError) as exc:
        stream_io.stream_download(client, "CODE", io.BytesIO())
    assert exc.value.code == "NETWORK_ERROR" and exc.value.retryable is True
    assert "read timeout" in str(exc.value)


def test_cli_boundary_maps_requests_errors_to_network_error() -> None:
    from gofile_tool.cli.engine import _map_exception

    for exc in (requests.ReadTimeout("x"), requests.ConnectionError("x")):
        mapped = _map_exception(exc)
        assert mapped.code == "NETWORK_ERROR" and mapped.retryable is True
    assert _map_exception(OSError("disk")).code == "FILESYSTEM_ERROR"


def test_guest_creation_replay_is_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    created = {"n": 0}

    class Session:
        def __enter__(self) -> "Session":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def request(self, method: str, url: str, **kw: Any) -> Any:
            created["n"] += 1
            if created["n"] < 3:
                return Response(status=429, payload={"status": "error-rateLimit"})
            return Response(
                payload={"status": "ok", "data": {"token": "guest-tok", "rootFolder": "r"}}
            )

    for retry_guest, expected in ((False, 1), (True, 3)):
        created["n"] = 0
        client = Gofile(
            token=None, auth_mode="api", retries=2, retry_guest=retry_guest, timeout=5, deadline=30
        )
        monkeypatch.setattr(client, "session", lambda: Session())
        monkeypatch.setattr(client, "pause", lambda attempt, end, retry_after=None: None)
        client.token = None

        monkeypatch.delenv("GOFILE_TOKEN", raising=False)
        if retry_guest:
            assert client.new_account() is True and client.token == "guest-tok"
        else:
            with pytest.raises(GofileError) as exc:
                client.new_account()
            assert exc.value.code == "RATE_LIMIT"
            assert "No automatic replay was attempted" in str(exc.value)
        assert created["n"] == expected, retry_guest

    created["n"] = 0
    client = Gofile(
        token=None, auth_mode="api", retries=1, retry_guest=True, timeout=5, deadline=30
    )
    monkeypatch.setattr(client, "session", lambda: Session())
    monkeypatch.setattr(client, "pause", lambda attempt, end, retry_after=None: None)
    client.token = None
    with pytest.raises(GofileError) as exc2:
        client.new_account()
    assert exc2.value.code == "RATE_LIMIT" and created["n"] == 2
    assert "2 attempt(s) were made" in str(exc2.value)


def test_archive_extract_member_retries_transient_store_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    import hashlib
    import json

    class _IndexResp(Response):
        def __init__(self, body: bytes) -> None:
            super().__init__(status=200)
            self.content = body

    payload = b"hello archive member"
    index = {
        "compression": "none",
        "members": {
            "pkg/mod.py": {
                "offset": 0,
                "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "mode": 0o644,
            }
        },
    }
    calls: dict[str, int] = {"n": 0}

    class Session:
        def __enter__(self) -> "Session":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def get(self, url: str, **kw: Any) -> Any:
            calls["n"] += 1
            if calls["n"] == 1:
                return Response(status=503, payload={"status": "error-server"})
            if "Range" in kw.get("headers", {}):
                calls["range"] = calls.get("range", 0) + 1
                if calls["range"] == 1:
                    return Response(status=429, payload={"status": "error-rateLimit"})
                return Response(data=payload, status=206)
            return _IndexResp(json.dumps(index).encode())

    client = Gofile(token="tok", auth_mode="api", retries=2)
    monkeypatch.setattr(client, "session", lambda: Session())
    monkeypatch.setattr(client, "pause", lambda attempt, end, retry_after=None: None)
    client.walk = lambda code, **kw: [  # type: ignore[method-assign]
        {"id": "i", "name": "x.tar.gftidx.json", "link": "https://store1.gofile.io/download/i/x"},
        {"id": "t", "name": "x.tar", "link": "https://store1.gofile.io/download/t/x"},
    ]
    out = tmp_path / "out"
    res = archive.archive_extract_member(client, "code", "pkg/mod.py", out)
    assert res["ok"] is True and res["size"] == len(payload)
    assert (out / "pkg" / "mod.py").read_bytes() == payload
    assert calls["n"] == 4


def test_store_status_classification_matches_the_download_path() -> None:
    from gofile_tool.transfers.fetch import transient_status_error

    limited = transient_status_error(429, "Pack part fetch")
    assert limited.code == "RATE_LIMIT" and limited.retryable is True
    unavailable = transient_status_error(503, "Pack part fetch")
    assert unavailable.code == "NETWORK_ERROR" and unavailable.retryable is True
    denied = transient_status_error(403, "Pack part fetch")
    assert denied.code == "ACCESS_DENIED" and denied.retryable is False
    assert denied.http_status == 403
    assert transient_status_error(401, "Remote slice").code == "ACCESS_DENIED"
    missing = transient_status_error(404, "Archive index fetch")
    assert missing.code == "NOT_FOUND" and missing.retryable is False
    assert transient_status_error(410, "Archive index fetch").code == "NOT_FOUND"
    other = transient_status_error(400, "Remote slice")
    assert other.code == "NETWORK_ERROR" and other.retryable is False


def _pull_client(
    remote_walk: list[dict[str, Any]],
    calls: list[str] | None = None,
    warnings: list[str] | None = None,
) -> Any:
    def get_one(f: dict[str, Any], out_root: Any, verify: bool, **kw: Any) -> dict[str, Any]:
        if calls is not None:
            calls.append(str(f.get("id", f["name"])))
        return {"file": f["name"], "ok": True, "md5_ok": True, "warnings": []}

    client = SimpleNamespace(
        deadline=30.0,
        walk=lambda code, password=None, _end=None: list(remote_walk),
        _get_one=get_one,
    )
    if warnings is not None:
        client.warnings = warnings
    return client


def _remote(name: str, *parts: str, **extra: Any) -> dict[str, Any]:
    entry = {
        "id": "/".join([*parts, name]),
        "name": name,
        "size": 1,
        "md5": "x",
        "_parts": list(parts),
    }
    entry.update(extra)
    return entry


@pytest.mark.parametrize(
    ("remote", "needle"),
    [
        ([_remote("A.txt"), _remote("a.txt")], "a.txt"),
        ([_remote("a"), _remote("b.txt", "a")], "a"),
        ([_remote("b.txt", "a"), _remote("a")], "a"),
        ([_remote("x.bin"), _remote("x.bin.part")], "x.bin.part"),
        ([_remote("x.bin.part"), _remote("x.bin")], "x.bin"),
        ([_remote("x"), _remote("y.txt", "x.part")], "x.part"),
        ([_remote("y.txt", "x.part"), _remote("x")], "x"),
    ],
)
def test_sync_pull_rejects_colliding_remote_destinations(
    tmp_path: Any, remote: list[dict[str, Any]], needle: str
) -> None:
    calls: list[str] = []
    with pytest.raises(GofileError) as err:
        sync.sync_pull(_pull_client(remote, calls), "code", tmp_path / "out")
    assert err.value.code == "COLLISION"
    assert f"Remote files collide at {tmp_path / 'out' / needle}" in str(err.value)
    # The ambiguity is reported before any worker touches the destination.
    assert calls == []
    assert not (tmp_path / "out").exists()


def test_sync_pull_accepts_distinct_remote_destinations(tmp_path: Any) -> None:
    calls: list[str] = []
    remote = [_remote("a.txt"), _remote("b.txt", "sub"), _remote("c.txt", "sub", "deep")]
    out = sync.sync_pull(_pull_client(remote, calls), "code", tmp_path / "out")
    assert out["downloaded"] == 3 and out["skipped"] == 0 and out["duplicates_skipped"] == 0
    assert sorted(calls) == ["a.txt", "sub/b.txt", "sub/deep/c.txt"]


def test_sync_pull_downloads_the_newest_duplicate_and_warns(tmp_path: Any) -> None:
    calls: list[str] = []
    warnings: list[str] = []
    remote = [
        _remote("a.txt", id="old", createTime=100),
        _remote("a.txt", id="new", createTime=200),
        _remote("b.txt"),
    ]
    dry = sync.sync_pull(_pull_client(remote), "code", tmp_path / "dry", dry_run=True)
    assert dry["to_download"] == 2 and dry["duplicates_skipped"] == 1
    assert sorted(dry["planned_downloads"]) == ["a.txt", "b.txt"]

    out = sync.sync_pull(_pull_client(remote, calls, warnings), "code", tmp_path / "out")
    assert sorted(calls) == ["b.txt", "new"]
    assert out["downloaded"] == 2 and out["duplicates_skipped"] == 1
    assert warnings == ["Skipped older remote duplicate of a.txt: id 'old'"]


def test_sync_pull_duplicate_tie_breaks_and_unusable_timestamps(tmp_path: Any) -> None:
    calls: list[str] = []
    remote = [
        _remote("tie.txt", id="tie-first", createTime=100),
        _remote("tie.txt", id="tie-last", createTime=100),
        _remote("num.txt", id="num-str", createTime="300"),
        _remote("num.txt", id="num-bad", createTime="oops"),
        _remote("num.txt", id="num-none", createTime=None),
        _remote("plain.txt", id="plain"),
    ]
    out = sync.sync_pull(_pull_client(remote, calls), "code", tmp_path / "out")
    assert sorted(calls) == ["num-str", "plain", "tie-last"]
    assert out["duplicates_skipped"] == 3


def test_sync_pull_caps_duplicate_warnings(tmp_path: Any) -> None:
    calls: list[str] = []
    warnings: list[str] = []
    remote = [_remote("dup.txt", id=f"d{i}", createTime=i) for i in range(23)]
    out = sync.sync_pull(_pull_client(remote, calls, warnings), "code", tmp_path / "out")
    # Two entries beyond the cap: the omission notice is emitted once, nothing after it.
    assert calls == ["d22"] and out["duplicates_skipped"] == 22
    assert len(warnings) == 21
    assert warnings[0] == "Skipped older remote duplicate of dup.txt: id 'd0'"
    assert warnings[-1] == "Further duplicate remote entries are omitted from this warning list"


def _push_tree(tmp_path: Any) -> Any:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_bytes(b"v1")
    (src / "keep.txt").write_bytes(b"same")
    return src


def _remote_names(client: Any, folder: str = "root1") -> list[str]:
    return sorted(str(f["name"]) for f in client.walk(folder))


def test_sync_push_replaces_the_superseded_remote_copy(tmp_path: Any) -> None:
    client = InMemoryGofileRepoClient()
    src = _push_tree(tmp_path)
    first = sync.sync_push(client, src, "root1")
    assert first["uploaded"] == 2 and first["replaced"] == 0
    (src / "a.txt").write_bytes(b"v2-changed")

    dry = sync.sync_push(client, src, "root1", dry_run=True)
    assert dry["planned_uploads"] == ["a.txt"] and dry["planned_replacements"] == 1

    second = sync.sync_push(client, src, "root1")
    assert second["uploaded"] == 1 and second["skipped"] == 1 and second["replaced"] == 1
    assert "replace_warnings" not in second
    assert _remote_names(client) == ["a.txt", "keep.txt"]
    kept = next(f for f in client.walk("root1") if f["name"] == "a.txt")
    assert client.http_blobs[kept["link"]] == b"v2-changed"

    # A pull now sees exactly one object per path.
    pulled = sync.sync_pull(_pull_client(client.walk("root1")), "root1", tmp_path / "out")
    assert pulled["duplicates_skipped"] == 0 and pulled["downloaded"] == 2


def test_sync_push_removes_extra_copies_of_a_matching_file(tmp_path: Any) -> None:
    client = InMemoryGofileRepoClient()
    src = _push_tree(tmp_path)
    sync.sync_push(client, src, "root1")
    for stale in (b"stale-1", b"stale-2"):
        (tmp_path / "a.txt").write_bytes(stale)
        client.upload(tmp_path / "a.txt", folder_id="root1")
    assert _remote_names(client).count("a.txt") == 3

    res = sync.sync_push(client, src, "root1")
    assert res["uploaded"] == 0 and res["skipped"] == 2 and res["replaced"] == 2
    assert _remote_names(client) == ["a.txt", "keep.txt"]


def test_sync_push_keeps_orphans_and_reports_failed_cleanup(tmp_path: Any) -> None:
    client = InMemoryGofileRepoClient()
    src = _push_tree(tmp_path)
    sync.sync_push(client, src, "root1")
    (tmp_path / "orphan.txt").write_bytes(b"remote-only")
    client.upload(tmp_path / "orphan.txt", folder_id="root1")
    (src / "a.txt").write_bytes(b"v2")

    class FailingDelete(InMemoryGofileRepoClient):
        def delete(self, ids: Any) -> dict[str, Any]:
            raise GofileError("RATE_LIMIT", "delete throttled")

    failing = FailingDelete()
    failing.folders = client.folders
    failing.files_by_id = client.files_by_id
    failing.http_blobs = client.http_blobs
    failing._seq = client._seq
    failing.warnings = []
    res = sync.sync_push(failing, src, "root1")
    assert res["uploaded"] == 1 and res["replaced"] == 0
    assert res["replace_warnings"] == [
        "Could not remove 1 superseded remote copies: delete throttled"
    ]
    assert failing.warnings == res["replace_warnings"]
    # The orphan and the superseded copy both stay; the next push retries.
    assert _remote_names(client) == ["a.txt", "a.txt", "keep.txt", "orphan.txt"]


def test_sync_push_keeps_the_old_copy_when_an_upload_fails(tmp_path: Any) -> None:
    client = InMemoryGofileRepoClient()
    src = _push_tree(tmp_path)
    sync.sync_push(client, src, "root1")
    (src / "a.txt").write_bytes(b"v2")
    client.upload_error = GofileError("NETWORK_ERROR", "upload boom")
    with pytest.raises(GofileError) as err:
        sync.sync_push(client, src, "root1")
    assert err.value.code == "NETWORK_ERROR"
    assert _remote_names(client) == ["a.txt", "keep.txt"]


def test_sync_push_mirror_counts_replacements_and_orphans(tmp_path: Any) -> None:
    client = InMemoryGofileRepoClient()
    src = _push_tree(tmp_path)
    sync.sync_push(client, src, "root1")
    (tmp_path / "orphan.txt").write_bytes(b"remote-only")
    client.upload(tmp_path / "orphan.txt", folder_id="root1")
    (src / "a.txt").write_bytes(b"v2")

    dry = sync.sync_push(client, src, "root1", mirror=True, dry_run=True)
    assert dry["planned_replacements"] == 1 and dry["planned_remote_deletes"] == 2
    assert dry["orphan_files"] == ["orphan.txt"]

    res = sync.sync_push(client, src, "root1", mirror=True)
    assert res["replaced"] == 1 and res["deleted_remote"] == 2
    assert _remote_names(client) == ["a.txt", "keep.txt"]


def _pack_children(client: Any, code: str, suffix: str) -> list[str]:
    return [
        key
        for key, entry in client.folders[code]["children"].items()
        if suffix in str(entry["name"])
    ]


def test_pack_inspect_counts_lost_parity_shards(tmp_path: Any) -> None:
    """`healable` must follow the intact-shard count, not the manifest parity count."""
    client = InMemoryGofileRepoClient()
    src = tmp_path / "p.bin"
    src.write_bytes(b"abcd" * (1 << 20))  # 4 MiB -> four 1 MiB parts
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20, parity_shards=4)
    code = str(up["pack_folder_id"])
    children = client.folders[code]["children"]

    full = pack.pack_inspect(client, code)
    assert full["missing_parts"] == [] and full["missing_parity"] == []
    assert full["parity_present"] == 4 and full["intact_shards"] == full["part_count"] + 4
    assert full["healable"] is True

    # Lose every data part: four parity shards still rebuild the four parts.
    for key in _pack_children(client, code, ".part."):
        del children[key]
    only_parity = pack.pack_inspect(client, code)
    assert len(only_parity["missing_parts"]) == only_parity["part_count"]
    assert only_parity["healable"] is True

    # Lose one parity shard as well: three intact shards cannot rebuild four parts.
    del children[_pack_children(client, code, ".parity.")[0]]
    short = pack.pack_inspect(client, code)
    assert len(short["missing_parity"]) == 1
    assert short["parity_present"] == 3
    assert short["intact_shards"] == short["part_count"] - 1
    assert short["healable"] is False

    # The zero-temp-disk unpack agrees: three intact shards cannot rebuild four parts.
    direct = DirectUnpackClient()
    direct.folders = client.folders
    direct.http_blobs = client.http_blobs
    direct.files_by_id = client.files_by_id
    with pytest.raises(GofileError) as err:
        pack.pack_download(direct, code, tmp_path / "out", direct_unpack=True)
    assert err.value.code == "INTEGRITY_ERROR"
    assert "Insufficient intact shards" in str(err.value)


# ----------------------------------------------------------------------------- N-09


def _parity_pack(
    tmp_path: Any, name: str, parity_shards: int
) -> tuple[InMemoryGofileRepoClient, Any, str]:
    """Upload a 4 MiB pack (four 1 MiB parts) and return `(client, source, pack folder)`."""
    client = InMemoryGofileRepoClient()
    src = tmp_path / name
    src.write_bytes(bytes(range(256)) * (16 << 10))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1 << 20, parity_shards=parity_shards
    )
    return client, src, str(up["pack_folder_id"])


def _share_state(target: Any, source: Any) -> Any:
    """Point a second in-memory client at the same remote state."""
    target.folders = source.folders
    target.http_blobs = source.http_blobs
    target.files_by_id = source.files_by_id
    target._seq = source._seq
    return target


class _CorruptingClient(InMemoryGofileRepoClient):
    """Fallback client whose staging directory gets one data part damaged."""

    victim_suffix = ".part.000002"

    def download(self, code: str, outdir: Any, **kw: Any) -> list[dict[str, Any]]:
        results = super().download(code, outdir, **kw)
        victim = next(Path(outdir).rglob(f"*{self.victim_suffix}"))
        victim.write_bytes(b"Z" * victim.stat().st_size)
        return results


class _FlakyClient(InMemoryGofileRepoClient):
    """Fallback client that reports one staged file as a failed download."""

    victim_suffix = ".part.000003"
    remove_victim = True

    def download(self, code: str, outdir: Any, **kw: Any) -> list[dict[str, Any]]:
        results = super().download(code, outdir, **kw)
        victim = next(Path(outdir).rglob(f"*{self.victim_suffix}"))
        if self.remove_victim:
            victim.unlink()
        for row in results:
            if row.get("file") == str(victim):
                row["ok"] = False
        return results


def test_pack_fallback_heals_missing_corrupt_and_failed_parts(tmp_path: Any) -> None:
    """The staging path (no `os.pwrite`) must rebuild lost parts from parity."""
    # A data part that no longer exists on the remote.
    client, src, code = _parity_pack(tmp_path, "a.bin", 4)
    del client.folders[code]["children"][_pack_children(client, code, ".part.000001")[0]]
    res = pack.pack_download(client, code, tmp_path / "out_missing", direct_unpack=True)
    assert res["ok"] is True and res["zero_temp_disk"] is False and res["recovered_shards"] == 1
    assert (tmp_path / "out_missing" / "a.bin").read_bytes() == src.read_bytes()

    # A staged part whose bytes no longer match the manifest.
    client2, src2, code2 = _parity_pack(tmp_path, "b.bin", 4)
    res_c = pack.pack_download(
        _share_state(_CorruptingClient(), client2), code2, tmp_path / "out_corrupt"
    )
    assert res_c["recovered_shards"] == 1
    assert (tmp_path / "out_corrupt" / "b.bin").read_bytes() == src2.read_bytes()

    # A part whose download failed is healed and reported as a warning.
    client3, src3, code3 = _parity_pack(tmp_path, "c.bin", 4)
    res_f = pack.pack_download(_share_state(_FlakyClient(), client3), code3, tmp_path / "out_flaky")
    assert res_f["recovered_shards"] == 1
    assert res_f["warnings"] == ["1 pack file(s) were unavailable and were healed from parity"]
    assert (tmp_path / "out_flaky" / "c.bin").read_bytes() == src3.read_bytes()

    # A parity shard that failed to download is not needed when every data part is intact.
    class _ParityFlaky(_FlakyClient):
        victim_suffix = ".parity.000000"
        remove_victim = False

    client4, src4, code4 = _parity_pack(tmp_path, "d.bin", 4)
    res_p = pack.pack_download(
        _share_state(_ParityFlaky(), client4), code4, tmp_path / "out_parity"
    )
    assert res_p["recovered_shards"] == 0 and "warnings" not in res_p
    assert (tmp_path / "out_parity" / "d.bin").read_bytes() == src4.read_bytes()


def test_pack_fallback_reports_unhealable_losses(tmp_path: Any) -> None:
    # More lost parts than parity shards.
    client, _src, code = _parity_pack(tmp_path, "e.bin", 2)
    children = client.folders[code]["children"]
    for key in _pack_children(client, code, ".part.")[:3]:
        del children[key]
    with pytest.raises(GofileError) as err:
        pack.pack_download(client, code, tmp_path / "out_e")
    assert err.value.code == "INTEGRITY_ERROR"
    assert "Missing or corrupt pack parts (3) exceed parity (2)" in str(err.value)
    assert not (tmp_path / "out_e" / "e.bin").exists()

    # The loss fits the parity count, but too few intact shards remain for Reed-Solomon.
    client2, _src2, code2 = _parity_pack(tmp_path, "f.bin", 4)
    children2 = client2.folders[code2]["children"]
    for key in _pack_children(client2, code2, ".part."):
        del children2[key]
    del children2[_pack_children(client2, code2, ".parity.")[0]]
    with pytest.raises(GofileError, match=r"Insufficient intact shards to reconstruct \(3 < 4\)"):
        pack.pack_download(client2, code2, tmp_path / "out_f")

    # Without parity the historical errors are preserved.
    client3, _src3, code3 = _parity_pack(tmp_path, "g.bin", 0)
    del client3.folders[code3]["children"][_pack_children(client3, code3, ".part.000000")[0]]
    with pytest.raises(GofileError, match="Missing pack part: g.bin.part.000000"):
        pack.pack_download(client3, code3, tmp_path / "out_g")
    client4, _src4, code4 = _parity_pack(tmp_path, "h.bin", 0)
    with pytest.raises(GofileError, match="Corrupt pack part: h.bin.part.000002"):
        pack.pack_download(_share_state(_CorruptingClient(), client4), code4, tmp_path / "out_h")

    # A failed download that parity cannot cover stays a partial failure.
    client5, _src5, code5 = _parity_pack(tmp_path, "i.bin", 0)
    with pytest.raises(GofileError) as err5:
        pack.pack_download(_share_state(_FlakyClient(), client5), code5, tmp_path / "out_i")
    assert err5.value.code == "PARTIAL_FAILURE"
    assert not (tmp_path / "out_i" / "i.bin").exists()

    # A forged parity shard that still matches its manifest digest reconstructs garbage.
    client6, _src6, code6 = _parity_pack(tmp_path, "j.bin", 4)
    children6 = client6.folders[code6]["children"]
    mkey = _pack_children(client6, code6, ".gftpack.json")[0]
    pkey = _pack_children(client6, code6, ".parity.000000")[0]
    doc = json.loads(client6.http_blobs[children6[mkey]["link"]])
    forged = b"F" * (1 << 20)
    client6.http_blobs[children6[pkey]["link"]] = forged
    for entry in doc["parity"]:
        if entry["name"] == children6[pkey]["name"]:
            entry["sha256"] = hashlib.sha256(forged).hexdigest()
    client6.http_blobs[children6[mkey]["link"]] = json.dumps(doc).encode("utf-8")
    del children6[_pack_children(client6, code6, ".part.000000")[0]]
    with pytest.raises(GofileError, match="Reed-Solomon healed shard failed SHA-256: 0"):
        pack.pack_download(client6, code6, tmp_path / "out_j")


def test_pack_manifest_validation_rejects_malformed_documents(tmp_path: Any) -> None:
    """Every structural defect in a `.gftpack.json` is a `SCHEMA_ERROR`, never a traceback."""
    client, _src, code = _parity_pack(tmp_path, "m.bin", 4)
    children = client.folders[code]["children"]
    mlink = str(children[_pack_children(client, code, ".gftpack.json")[0]]["link"])
    valid = json.loads(client.http_blobs[mlink])
    assert pack.pack_inspect(client, code)["ok"] is True

    def set_part(doc: dict[str, Any], **fields: Any) -> None:
        doc["parts"][0].update(fields)

    def set_parity(doc: dict[str, Any], **fields: Any) -> None:
        doc["parity"][0].update(fields)

    mutations: list[tuple[str, Any]] = [
        ("pack_version", lambda d: d.update(pack_version=3)),
        ("pack_version-bool", lambda d: d.update(pack_version=True)),
        ("parts-not-list", lambda d: d.update(parts="bad")),
        ("original-name-empty", lambda d: d.update(original_name="")),
        ("original-name-int", lambda d: d.update(original_name=5)),
        ("total-size-negative", lambda d: d.update(total_size=-1)),
        ("total-size-str", lambda d: d.update(total_size="10")),
        ("total-size-bool", lambda d: d.update(total_size=True)),
        ("part-count-mismatch", lambda d: d.update(part_count=99)),
        ("part-count-str", lambda d: d.update(part_count="4")),
        ("part-not-object", lambda d: d["parts"].__setitem__(0, "nope")),
        ("part-name-empty", lambda d: set_part(d, name="")),
        ("part-name-int", lambda d: set_part(d, name=5)),
        ("part-size-negative", lambda d: set_part(d, size=-1)),
        ("part-offset-str", lambda d: set_part(d, offset="x")),
        ("part-sha-int", lambda d: set_part(d, sha256=5)),
        ("part-sha-empty", lambda d: set_part(d, sha256="")),
        ("part-shard-code-int", lambda d: set_part(d, shard_code=5)),
        ("part-name-duplicate", lambda d: d["parts"][1].update(name=d["parts"][0]["name"])),
        ("part-offset-gap", lambda d: d["parts"][1].update(offset=d["parts"][1]["offset"] + 1)),
        ("parts-do-not-cover", lambda d: d.update(total_size=d["total_size"] + 1)),
        ("sha256-int", lambda d: d.update(sha256=5)),
        ("merkle-int", lambda d: d.update(merkle_sha256=5)),
        ("chunk-size-str", lambda d: d.update(chunk_size="1MiB")),
        ("parity-shards-str", lambda d: d.update(parity_shards="4")),
        ("parity-not-list", lambda d: d.update(parity="bad")),
        ("parity-declared-without-entries", lambda d: d.pop("parity")),
        ("shard-unit-missing", lambda d: d.pop("shard_unit")),
        ("shard-unit-zero", lambda d: d.update(shard_unit=0)),
        ("parity-count-mismatch", lambda d: d.update(parity_shards=5)),
        (
            "part-larger-than-shard-unit",
            lambda d: d.update(
                shard_unit=1, parity=[{**entry, "size": 1} for entry in d["parity"]]
            ),
        ),
        (
            "rs-limits",
            lambda d: d.update(
                parts=[
                    {"name": f"p{i}", "offset": 0, "size": 0, "sha256": "a" * 64}
                    for i in range(129)
                ],
                total_size=0,
                part_count=129,
                parity_shards=1,
                shard_unit=1,
                parity=[{"index": 0, "name": "par0", "size": 1, "sha256": "b" * 64}],
            ),
        ),
        ("parity-not-object", lambda d: d["parity"].__setitem__(0, "nope")),
        ("parity-index-range", lambda d: set_parity(d, index=9)),
        ("parity-index-str", lambda d: set_parity(d, index="0")),
        ("parity-index-duplicate", lambda d: d["parity"][1].update(index=0)),
        ("parity-name-duplicate", lambda d: set_parity(d, name=d["parts"][0]["name"])),
        ("parity-name-empty", lambda d: set_parity(d, name="")),
        ("parity-size-mismatch", lambda d: set_parity(d, size=5)),
        ("parity-sha-int", lambda d: set_parity(d, sha256=5)),
        ("parity-shard-code-int", lambda d: set_parity(d, shard_code=5)),
    ]
    for label, mutate in mutations:
        doc = json.loads(json.dumps(valid))
        mutate(doc)
        client.http_blobs[mlink] = json.dumps(doc).encode("utf-8")
        with pytest.raises(GofileError) as err:
            pack.pack_inspect(client, code)
        assert err.value.code == "SCHEMA_ERROR", label

    # A single-pass pack legitimately has no whole-file digest.
    nullable = json.loads(json.dumps(valid))
    nullable["sha256"] = None
    client.http_blobs[mlink] = json.dumps(nullable).encode("utf-8")
    assert pack.pack_inspect(client, code)["sha256"] is None

    for label, raw in (
        ("not-json", b"{not json"),
        ("bad-utf8", b"\xff\xfe\x00"),
        ("deep-nesting", b"[" * 200_000),
        ("json-array", b"[1, 2, 3]"),
        ("json-null", b"null"),
    ):
        client.http_blobs[mlink] = raw
        with pytest.raises(GofileError) as err:
            pack.pack_inspect(client, code)
        assert err.value.code == "SCHEMA_ERROR", label


class _TruncatingClient(InMemoryGofileRepoClient):
    """Fallback client whose staging directory gets one data part cut short."""

    victim_suffix = ".part.000001"

    def download(self, code: str, outdir: Any, **kw: Any) -> list[dict[str, Any]]:
        results = super().download(code, outdir, **kw)
        victim = next(Path(outdir).rglob(f"*{self.victim_suffix}"))
        victim.write_bytes(victim.read_bytes()[:10])
        return results


class _BadParityClient(InMemoryGofileRepoClient):
    """Fallback client whose staging directory gets one parity shard damaged."""

    victim_suffix = ".parity.000001"

    def download(self, code: str, outdir: Any, **kw: Any) -> list[dict[str, Any]]:
        results = super().download(code, outdir, **kw)
        victim = next(Path(outdir).rglob(f"*{self.victim_suffix}"))
        victim.write_bytes(b"P" * victim.stat().st_size)
        return results


def test_pack_fallback_handles_truncated_parts_short_tail_and_bad_parity(tmp_path: Any) -> None:
    # A truncated staged part counts as lost and is rebuilt from parity.
    client, src, code = _parity_pack(tmp_path, "k.bin", 4)
    res = pack.pack_download(_share_state(_TruncatingClient(), client), code, tmp_path / "out_k")
    assert res["recovered_shards"] == 1
    assert (tmp_path / "out_k" / "k.bin").read_bytes() == src.read_bytes()

    # Without parity a truncated part is still a plain integrity error.
    client2, _src2, code2 = _parity_pack(tmp_path, "l.bin", 0)
    with pytest.raises(GofileError, match="Corrupt pack part: l.bin.part.000001"):
        pack.pack_download(_share_state(_TruncatingClient(), client2), code2, tmp_path / "out_l")

    # A short final part is zero-padded to the shard unit before Reed-Solomon.
    client3 = InMemoryGofileRepoClient()
    src3 = tmp_path / "n.bin"
    src3.write_bytes(bytes(range(256)) * (16 << 10) + b"t" * 777)
    up3 = pack.pack_upload(client3, src3, folder_id="root1", chunk_size=1 << 20, parity_shards=4)
    code3 = str(up3["pack_folder_id"])
    del client3.folders[code3]["children"][_pack_children(client3, code3, ".part.000000")[0]]
    res3 = pack.pack_download(client3, code3, tmp_path / "out_n")
    assert res3["recovered_shards"] == 1 and res3["size"] == src3.stat().st_size
    assert (tmp_path / "out_n" / "n.bin").read_bytes() == src3.read_bytes()

    # A staged parity shard with the wrong bytes is skipped; the others still heal.
    client4, src4, code4 = _parity_pack(tmp_path, "o.bin", 4)
    del client4.folders[code4]["children"][_pack_children(client4, code4, ".part.000002")[0]]
    res4 = pack.pack_download(_share_state(_BadParityClient(), client4), code4, tmp_path / "out_o")
    assert res4["recovered_shards"] == 1
    assert (tmp_path / "out_o" / "o.bin").read_bytes() == src4.read_bytes()
