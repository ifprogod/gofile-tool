"""Sync pull/push: colliding and duplicate destinations, superseded copies, orphans."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import sync
from tests.support.repo_client import InMemoryGofileRepoClient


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


def _push_tree(tmp_path: Any) -> Any:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_bytes(b"v1")
    (src / "keep.txt").write_bytes(b"same")
    return src


def _remote_names(client: Any, folder: str = "root1") -> list[str]:
    return sorted(str(f["name"]) for f in client.walk(folder))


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
