"""Dedup and clone edge branches."""

from __future__ import annotations

from typing import Any

import pytest

import gofile_tool.api.dedup as dedup_mod
from gofile_tool import GofileError
from gofile_tool.api.dedup import clone_content, dedup_folder


def test_dedup_and_clone_edge_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    pages: dict[tuple[str, int], dict[str, Any]] = {
        ("root", 1): {
            "data": {
                "type": "folder",
                "children": {
                    f"c{i}": (
                        {"id": "sub", "type": "folder", "name": "sub"}
                        if i == 0
                        else {"id": "root", "type": "folder", "name": "cycle"}
                        if i == 1
                        else {"id": None, "type": "file", "name": "bad"}
                        if i == 2
                        else {"id": "nomd5", "type": "file", "name": "x.bin", "size": 1, "md5": ""}
                        if i == 3
                        else {"id": f"other{i}", "type": "note", "name": f"n{i}"}
                    )
                    for i in range(1000)
                },
            },
            "metadata": {"hasNextPage": True},
        },
        ("root", 2): {
            "data": {
                "type": "folder",
                "children": {
                    "dup": {"id": "sub", "type": "folder", "name": "sub"},
                    "extra": {
                        "id": "extra1",
                        "type": "file",
                        "name": "e.bin",
                        "size": 2,
                        "md5": "def",
                        "createTime": 2,
                    },
                },
            },
            "metadata": {"hasNextPage": False},
        },
        ("sub", 1): {
            "data": {
                "type": "folder",
                "children": [
                    {
                        "id": "f1",
                        "type": "file",
                        "name": "a.bin",
                        "size": 3,
                        "md5": "abc",
                        "createTime": 1,
                    }
                ],
            },
            "metadata": {"hasNextPage": False},
        },
    }

    class FakeClient:
        deadline = 30.0

        def require_owner(self) -> None:
            return None

        def info(self, code: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
            if code == "notfolder":
                return {"data": {"type": "file"}}
            if code == "missingid":
                return {"data": {"type": "folder", "id": "   "}}
            return pages[(code, page)]

    monkeypatch.setattr(dedup_mod, "MAX_DEDUP_PAGES", 2)
    res = dedup_folder(FakeClient(), "root", recursive=True, same_name=False, apply=False)
    assert res["scanned_files"] == 3
    assert res["duplicate_groups"] == 0

    with pytest.raises(GofileError) as exc:
        dedup_folder(FakeClient(), "notfolder")
    assert exc.value.code == "INVALID_INPUT"

    with pytest.raises(GofileError) as exc2:
        clone_content(FakeClient(), "missingid", "destfolder")
    assert exc2.value.code == "SCHEMA_ERROR"
