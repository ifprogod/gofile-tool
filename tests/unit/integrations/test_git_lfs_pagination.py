"""Regression tests: Git LFS object lookups read every page instead of the first."""

from __future__ import annotations

import hashlib
import io
import json
import time
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.integrations import git_lfs

OID = hashlib.sha256(b"late-page object").hexdigest()
PREFIX = OID[:2]


class PagedClient:
    """Folder client whose `info` honours `page`/`page_size` like the real API."""

    def __init__(self, folders: dict[str, list[dict[str, Any]]], page_size: int = 2) -> None:
        self.folders = folders
        self.page_size = page_size
        self.pages: list[tuple[str, int]] = []
        self.created: list[str] = []
        self.token = "tok"
        self.deadline = 30.0

    def _page(self, code: str, page: int) -> dict[str, Any]:
        items = self.folders[code]
        lo = (page - 1) * self.page_size
        children = {
            str(i): item for i, item in enumerate(items[lo : lo + self.page_size], start=lo)
        }
        return {
            "data": {"id": code, "type": "folder", "children": children},
            "metadata": {
                "hasNextPage": lo + self.page_size < len(items),
                "totalPages": max(1, -(-len(items) // self.page_size)),
                "totalCount": len(items),
            },
        }

    def info(self, code: str, page: int = 1, page_size: int = 1000, **kw: Any) -> dict[str, Any]:
        assert page_size == git_lfs._LFS_PAGE_SIZE
        self.pages.append((code, page))
        return self._page(code, page)

    def manage(self, action: str, code: str, **kw: Any) -> dict[str, Any]:
        assert action == "mkdir"
        name = str(kw["value"])
        self.created.append(name)
        self.folders[code].append({"id": f"new-{name}", "type": "folder", "name": name})
        return {"data": {"id": f"new-{name}"}}


def _folder(name: str) -> dict[str, Any]:
    return {"id": f"id-{name}", "type": "folder", "name": name}


def _file(name: str, size: int = 1) -> dict[str, Any]:
    return {"id": f"id-{name}", "type": "file", "name": name, "size": size}


def test_find_lfs_object_reads_every_page() -> None:
    # The shard sits on root page 3 and the object on shard page 2.
    root = [_folder(f"{index:02x}") for index in range(4)] + [_folder(PREFIX)]
    shard = [_file("0" * 64), _file("1" * 64), _file(OID, size=16)]
    client = PagedClient({"root": root, "id-" + PREFIX: shard})
    shard_id, item = git_lfs._find_lfs_object(client, "root", OID, time.monotonic() + 5)
    assert shard_id == f"id-{PREFIX}"
    assert item is not None and item["name"] == OID and item["size"] == 16
    assert ("root", 3) in client.pages and (f"id-{PREFIX}", 2) in client.pages


def test_find_lfs_object_missing_scans_to_last_page() -> None:
    root = [_folder(f"{index:02x}") for index in range(5)]
    shard = [_file("0" * 64), _file("1" * 64), _file("2" * 64)]
    client = PagedClient({"root": root, "id-00": shard})
    assert git_lfs._find_lfs_object(client, "root", OID, time.monotonic() + 5) == (None, None)
    assert [page for code, page in client.pages if code == "root"] == [1, 2, 3]

    client2 = PagedClient({"root": [_folder(PREFIX)], "id-" + PREFIX: shard})
    shard_id, item = git_lfs._find_lfs_object(client2, "root", OID, time.monotonic() + 5)
    assert shard_id == f"id-{PREFIX}" and item is None
    assert [page for code, page in client2.pages if code.startswith("id-")] == [1, 2]


def test_ensure_prefix_folder_reuses_late_shard() -> None:
    root = [_folder(f"{index:02x}") for index in range(5)] + [_folder(PREFIX)]
    client = PagedClient({"root": root})
    assert git_lfs._ensure_prefix_folder(client, "root", PREFIX, time.monotonic() + 5) == (
        f"id-{PREFIX}"
    )
    assert client.created == []
    assert git_lfs._ensure_prefix_folder(client, "root", "zz", time.monotonic() + 5) == "new-zz"
    assert client.created == ["zz"]


class LegacyClient:
    """Client returning two-item pages, with or without pagination metadata."""

    def __init__(self, items: list[dict[str, Any]], **meta: Any) -> None:
        self.items = items
        self.meta = meta
        self.calls = 0

    def info(self, code: str, page: int = 1, page_size: int = 1000, **kw: Any) -> dict[str, Any]:
        assert page_size == git_lfs._LFS_PAGE_SIZE
        self.calls += 1
        lo = (page - 1) * page_size
        out: dict[str, Any] = {
            "data": {
                "id": code,
                "type": "folder",
                "children": list(self.items[lo : lo + page_size]),
            }
        }
        if self.meta:
            out["metadata"] = {k: (v(page) if callable(v) else v) for k, v in self.meta.items()}
        return out


def test_pagination_termination_variants(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(git_lfs, "_LFS_PAGE_SIZE", 2)
    target = _file(OID)
    items = [_file("a"), _file("b"), target]

    legacy = LegacyClient(items)
    assert [c["name"] for c in git_lfs._iter_children(legacy, "x", 0.0)] == ["a", "b", OID]
    assert legacy.calls == 2

    empty = LegacyClient([])
    assert list(git_lfs._iter_children(empty, "x", 0.0)) == []
    assert empty.calls == 1

    total_pages = LegacyClient(items, totalPages=lambda page: 1)
    assert len(list(git_lfs._iter_children(total_pages, "x", 0.0))) == 2
    assert total_pages.calls == 1

    total_count = LegacyClient(items, totalCount=2)
    assert len(list(git_lfs._iter_children(total_count, "x", 0.0))) == 2
    assert total_count.calls == 1

    more_false = LegacyClient(items, hasNextPage=False)
    assert len(list(git_lfs._iter_children(more_false, "x", 0.0))) == 2

    dedup = LegacyClient([{"id": "same", "type": "file", "name": "a"}] * 2)
    assert len(list(git_lfs._iter_children(dedup, "x", 0.0))) == 1

    missing_id = LegacyClient([{"type": "file", "name": "a"}])
    assert len(list(git_lfs._iter_children(missing_id, "x", 0.0))) == 1


def test_pagination_safety_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(git_lfs, "_LFS_PAGE_SIZE", 2)
    monkeypatch.setattr(git_lfs, "_LFS_MAX_PAGES", 3)
    endless = LegacyClient([_file(str(index)) for index in range(10)], hasNextPage=True)
    with pytest.raises(GofileError) as exc:
        list(git_lfs._iter_children(endless, "x", 0.0))
    assert exc.value.code == "SCHEMA_ERROR"
    assert endless.calls == 3


class _Resp:
    status_code = 200

    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def iter_content(self, size: int) -> Any:
        yield self.payload


class _Session:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def get(self, url: str, **kw: Any) -> _Resp:
        return _Resp(self.payload)

    def __enter__(self) -> "_Session":
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def test_agent_download_finds_object_beyond_first_page(tmp_path: Any) -> None:
    payload = b"late-page object"
    root = [_folder(f"{index:02x}") for index in range(4)] + [_folder(PREFIX)]
    shard = [
        _file("0" * 64),
        _file("1" * 64),
        {**_file(OID, size=len(payload)), "link": "https://store-eu1.gofile.io/download/xyz"},
    ]
    client = PagedClient({"root": root, "id-" + PREFIX: shard})
    client.require_owner = lambda: None  # type: ignore[attr-defined]
    client.session = lambda: _Session(payload)  # type: ignore[attr-defined]
    client.remaining = lambda end: 5.0  # type: ignore[attr-defined]

    out = io.StringIO()
    stream = io.StringIO(
        "\n".join(
            json.dumps(item)
            for item in (
                {"event": "init"},
                {"event": "download", "oid": OID, "size": len(payload)},
                {"event": "terminate"},
            )
        )
        + "\n"
    )
    stats = git_lfs.run_git_lfs_agent(
        lambda: client, "root", stream, out, staging_dir=tmp_path / "stage"
    )
    assert stats == {"uploads": 0, "downloads": 1, "errors": 0}, out.getvalue()
    done = next(json.loads(line) for line in out.getvalue().splitlines() if '"complete"' in line)
    assert done["oid"] == OID and "error" not in done
    assert (tmp_path / "stage" / f"dl-{OID}").read_bytes() == payload
