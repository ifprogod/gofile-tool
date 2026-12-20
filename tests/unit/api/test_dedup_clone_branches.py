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
    assert res["files_without_md5"] == 1
    assert res["duplicate_groups"] == 0

    with pytest.raises(GofileError) as exc:
        dedup_folder(FakeClient(), "notfolder")
    assert exc.value.code == "INVALID_INPUT"

    with pytest.raises(GofileError) as exc2:
        clone_content(FakeClient(), "missingid", "destfolder")
    assert exc2.value.code == "SCHEMA_ERROR"


def test_dedup_follows_explicit_next_page_even_when_page_is_short() -> None:
    class Client:
        deadline = 30.0

        def require_owner(self) -> None:
            pass

        def info(self, code: str, *, page: int = 1, **kwargs: Any) -> dict[str, Any]:
            return {
                "data": {
                    "type": "folder",
                    "children": [
                        {
                            "id": f"id{page}",
                            "name": f"file{page}",
                            "type": "file",
                            "size": 1,
                            "md5": "abc",
                        }
                    ],
                },
                "metadata": {"hasNextPage": page == 1},
            }

    result = dedup_folder(Client(), "root")
    assert result["scanned_files"] == 2
    assert result["duplicate_groups"] == 1
    assert result["applied"] is False


@pytest.mark.parametrize("mode", ["stuck", "limit", "unknown-limit"])
def test_dedup_fails_closed_before_deletion_on_incomplete_scan(
    mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Client:
        deadline = 30.0
        deleted: list[list[str]] = []

        def require_owner(self) -> None:
            pass

        def info(self, code: str, *, page: int = 1, **kwargs: Any) -> dict[str, Any]:
            count = 1000 if mode == "unknown-limit" else 2
            children = [
                {"id": f"id{i}", "name": f"file{i}", "type": "file", "size": 1, "md5": "abc"}
                for i in range(count)
            ]
            return {
                "data": {"type": "folder", "children": children},
                "metadata": {} if mode == "unknown-limit" else {"hasNextPage": True},
            }

        def delete(self, ids: list[str]) -> None:
            self.deleted.append(ids)

    monkeypatch.setattr(dedup_mod, "MAX_DEDUP_PAGES", 2 if mode == "stuck" else 1)
    client = Client()
    with pytest.raises(GofileError) as err:
        dedup_folder(client, "root", apply=True)
    assert err.value.code == "SCHEMA_ERROR"
    assert client.deleted == []


def test_dedup_accepts_short_final_page_without_pagination_metadata() -> None:
    class Client:
        deadline = 30.0

        def require_owner(self) -> None:
            pass

        def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
            return {
                "data": {
                    "type": "folder",
                    "children": [{"id": "one", "name": "one", "type": "file", "md5": "abc"}],
                }
            }

    assert dedup_folder(Client(), "root")["scanned_files"] == 1
