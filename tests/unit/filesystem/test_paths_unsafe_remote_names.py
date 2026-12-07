"""Regression tests for the unsafe-remote-name audit finding (R-01)."""

from __future__ import annotations

import time
from typing import Any

import pytest

from gofile_tool.api import dedup
from gofile_tool.api.contents import ContentMixin
from gofile_tool.cli import tui
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import NameGuard, is_safe_component, printable_name
from gofile_tool.jobs import lifecycle
from gofile_tool.transfers import repo, sync

UNSAFE = "bad:name"


class FakeContent(ContentMixin):
    """Minimal content client serving one canned folder tree."""

    def __init__(self, tree: dict[str, dict[str, Any]], **kwargs: Any) -> None:
        self.tree = tree
        self.token = "tok"
        self.deadline = 60.0
        self.warnings: list[str] = []
        self.strict_names = bool(kwargs.get("strict_names", False))

    def info(
        self,
        code: str,
        page: int = 1,
        page_size: int = 100,
        password: Any = None,
        *,
        _end: float | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        node = self.tree[code]
        children = node.get("children", {})
        return {
            "data": node,
            "metadata": {
                "hasNextPage": False,
                "totalPages": 1,
                "totalCount": len(children),
            },
        }


def _tree() -> dict[str, dict[str, Any]]:
    sub = {
        "id": "c",
        "type": "folder",
        "name": "sub",
        "children": {
            "d": {"id": "d", "type": "file", "name": "ok2.txt", "size": 2, "md5": "3" * 32},
            "e": {"id": "e", "type": "folder", "name": "con", "children": {}},
        },
    }
    con = {
        "id": "e",
        "type": "folder",
        "name": "con",
        "children": {
            "f": {"id": "f", "type": "file", "name": "hidden.txt", "size": 1, "md5": "4" * 32}
        },
    }
    return {
        "root": {
            "id": "root",
            "type": "folder",
            "name": "root",
            "children": {
                "a": {"id": "a", "type": "file", "name": "good.txt", "size": 3, "md5": "1" * 32},
                "b": {"id": "b", "type": "file", "name": UNSAFE, "size": 1, "md5": "2" * 32},
                "c": sub,
            },
        },
        "c": sub,
        "e": con,
        "solo": {"id": "solo", "type": "file", "name": UNSAFE, "size": 1, "md5": "5" * 32},
    }


def test_walk_skips_unsafe_children_and_warns() -> None:
    client = FakeContent(_tree())
    files = client.walk("root")
    assert sorted(f["name"] for f in files) == ["good.txt", "ok2.txt"]
    assert [f["_parts"] for f in files if f["name"] == "ok2.txt"] == [["sub"]]
    assert len(client.warnings) == 2
    assert UNSAFE in client.warnings[0] and "con" in client.warnings[1]

    # A directly targeted item keeps failing: skipping it would hide the request.
    with pytest.raises(GofileError) as exc:
        client.walk("solo")
    assert exc.value.code == "UNSAFE_PATH"


def test_walk_strict_mode_still_fails() -> None:
    client = FakeContent(_tree(), strict_names=True)
    with pytest.raises(GofileError) as exc:
        client.walk("root")
    assert exc.value.code == "UNSAFE_PATH"
    assert client.warnings == []


def test_name_guard_policy_and_warning_budget() -> None:
    assert is_safe_component("fine.txt") and is_safe_component("tên tiếng Việt.txt")
    assert not is_safe_component(UNSAFE) and not is_safe_component(None)
    assert printable_name("a\x07b\nc") == "a?b?c"
    assert printable_name("x" * 200) == "x" * 80
    assert printable_name(12) == "12"

    guard = NameGuard()
    assert guard.allows("ok") is True
    for index in range(NameGuard.WARNING_LIMIT + 3):
        assert guard.allows(f"bad{index}:") is False
    assert guard.skipped == NameGuard.WARNING_LIMIT + 3
    assert len(guard.local) == NameGuard.WARNING_LIMIT + 1
    assert guard.local[-1].startswith("Further unsafe remote names")

    sink: list[str] = []
    client = type("C", (), {"strict_names": True, "warnings": sink})()
    strict = NameGuard(client)
    with pytest.raises(GofileError):
        strict.allows(UNSAFE)
    assert sink == [] and strict.skipped == 0


def test_dedup_skips_unsafe_names() -> None:
    client = FakeContent(_tree())
    result = dedup.dedup_folder(client, "root", recursive=True, apply=False)
    assert result["scanned_files"] == 2
    assert len(client.warnings) == 2
    strict = FakeContent(_tree(), strict_names=True)
    with pytest.raises(GofileError):
        dedup.dedup_folder(strict, "root", recursive=True, apply=False)


def test_lifecycle_audit_skips_unsafe_names() -> None:
    client = FakeContent(_tree())
    items = lifecycle._scan_lifecycle_nodes(client, "root", time.monotonic() + 30)
    assert sorted(item["path"] for item in items) == ["/", "good.txt", "sub", "sub/ok2.txt"]
    assert len(client.warnings) == 2
    strict = FakeContent(_tree(), strict_names=True)
    with pytest.raises(GofileError):
        lifecycle._scan_lifecycle_nodes(strict, "root", time.monotonic() + 30)


def test_sync_index_skips_unsafe_names() -> None:
    client = FakeContent(_tree())
    dirs, files = sync._index_remote_tree(client, "root", time.monotonic() + 30)
    assert sorted(files) == ["good.txt", "sub/ok2.txt"]
    assert sorted(dirs) == ["", "sub"]
    assert len(client.warnings) == 2
    strict = FakeContent(_tree(), strict_names=True)
    with pytest.raises(GofileError):
        sync._index_remote_tree(strict, "root", time.monotonic() + 30)


def test_repo_listing_skips_unsafe_names() -> None:
    client = FakeContent(_tree())
    dirs, files = repo._list_folder_all(client, "root", time.monotonic() + 30)
    assert sorted(files) == ["good.txt"] and list(dirs) == ["sub"]
    assert len(client.warnings) == 1
    strict = FakeContent(_tree(), strict_names=True)
    with pytest.raises(GofileError):
        repo._list_folder_all(strict, "root", time.monotonic() + 30)


def test_tui_snapshot_skips_unsafe_names(tmp_path: Any) -> None:
    client = FakeContent(_tree())
    snapshot = tui.collect_tui_snapshot(client, local_dir=tmp_path, remote_target="root")
    assert [entry["name"] for entry in snapshot["remote_entries"]] == ["good.txt", "sub/"]
    assert len(client.warnings) == 1
    strict = FakeContent(_tree(), strict_names=True)
    with pytest.raises(GofileError):
        tui.collect_tui_snapshot(strict, local_dir=tmp_path, remote_target="root")
