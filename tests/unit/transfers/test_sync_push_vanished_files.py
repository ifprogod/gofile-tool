"""Sync push: files that vanish after planning and planned paths that are not files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import sync
from tests.support.repo_client import InMemoryGofileRepoClient

_REAL_PLAN = sync.plan_upload


def _vanishing_plan(monkeypatch: pytest.MonkeyPatch, victim: Path) -> None:
    def plan(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = _REAL_PLAN(*args, **kwargs)
        victim.unlink()
        return result

    monkeypatch.setattr(sync.push, "plan_upload", plan)


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"workers": 1},
        {"hash_cache": "hc.db"},
    ],
    ids=["parallel-hashes", "serial-hashes", "hash-cache"],
)
def test_sync_push_skips_a_file_that_vanished_after_planning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kwargs: dict[str, Any]
) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_bytes(b"alpha")
    (src / "keep.txt").write_bytes(b"same")
    client = InMemoryGofileRepoClient()
    options = dict(kwargs)
    if "hash_cache" in options:
        options["hash_cache"] = str(tmp_path / options["hash_cache"])
    assert sync.sync_push(client, src, "root1", **options)["uploaded"] == 2

    _vanishing_plan(monkeypatch, src / "a.txt")
    dry = sync.sync_push(client, src, "root1", dry_run=True, mirror=True, **options)
    assert dry["vanished"] == ["a.txt"] and dry["planned_uploads"] == []
    assert dry["orphan_files"] == [] and dry["planned_remote_deletes"] == 0

    (src / "a.txt").write_bytes(b"alpha")
    _vanishing_plan(monkeypatch, src / "a.txt")
    result = sync.sync_push(client, src, "root1", mirror=True, **options)
    assert result["vanished"] == ["a.txt"]
    assert result["uploaded"] == 0 and result["skipped"] == 1 and result["deleted_remote"] == 0
    if "hash_cache" in options:
        # The dry run already pruned the row of the file that vanished there.
        assert dry["hash_cache"] == {
            "cache_hits": 1,
            "cache_misses": 0,
            "vanished": 1,
            "pruned": 1,
        }
        assert result["hash_cache"] == {
            "cache_hits": 1,
            "cache_misses": 0,
            "vanished": 1,
            "pruned": 0,
        }
    # The remote object of the vanished file is kept for the next run.
    assert sorted(str(f["name"]) for f in client.walk("root1")) == ["a.txt", "keep.txt"]

    # A single-file directory takes the serial path of the hash pool. `a.txt` is already
    # gone (the patched planner unlinked it); drop the other file and add one of its own.
    monkeypatch.undo()
    (src / "keep.txt").unlink()
    (src / "solo.txt").write_bytes(b"solo")
    _vanishing_plan(monkeypatch, src / "solo.txt")
    solo = sync.sync_push(client, src, "root1", mirror=True, **options)
    assert solo["vanished"] == ["solo.txt"] and solo["uploaded"] == 0


def test_sync_push_still_fails_when_a_planned_path_is_not_a_regular_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a vanished path is tolerated; any other unsafe source still fails the push."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_bytes(b"alpha")
    client = InMemoryGofileRepoClient()

    def plan(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = _REAL_PLAN(*args, **kwargs)
        # The path still exists after planning, but it is no longer a regular file.
        (src / "a.txt").unlink()
        (src / "a.txt").mkdir()
        return result

    monkeypatch.setattr(sync.push, "plan_upload", plan)
    with pytest.raises(GofileError) as caught:
        sync.sync_push(client, src, "root1")
    assert caught.value.code == "INVALID_INPUT"
