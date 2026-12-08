"""Upload tree boundaries: worker validation, partial failure, resume and reconcile."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import Gofile, GofileError


def test_upload_tree_boundary_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:

    # --- upload_tree.py branches ---
    ut_src = tmp_path / "ut_src"
    (ut_src / "sub").mkdir(parents=True)
    (ut_src / "a.txt").write_bytes(b"aaa")
    (ut_src / "sub" / "b.txt").write_bytes(b"bbb")
    c_ut = Gofile(token="tok", auth_mode="api")
    with pytest.raises(GofileError):
        c_ut.upload_tree(ut_src, "dest", tmp_path / "j_badw", workers=0)

    # First upload a.txt cleanly, fail b.txt with unverified remote, then resume+reconcile:
    calls_ut = {"b": 0}
    monkeypatch.setattr(
        c_ut,
        "request",
        lambda method, path, **kw: {"data": {"id": "subid"}},
    )

    def fake_ut_upload(path: Path, **kw: Any) -> dict[str, Any]:
        p = Path(path)
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        md5 = hashlib.md5(p.read_bytes(), usedforsecurity=False).hexdigest()
        if p.name == "b.txt" and calls_ut["b"] == 0:
            calls_ut["b"] += 1
            return {"file_id": "bfid", "sha256": sha, "md5": md5, "verified_remote": False}
        return {
            "file_id": f"id-{p.name.replace('.', '-')}",
            "sha256": sha,
            "md5": md5,
            "verified_remote": True,
        }

    monkeypatch.setattr(c_ut, "upload", fake_ut_upload)
    a_md5 = hashlib.md5(b"aaa", usedforsecurity=False).hexdigest()

    def fake_ut_info(code: str, **kw: Any) -> dict[str, Any]:
        if code == "id-a-txt":
            return {
                "data": {"id": "id-a-txt", "type": "file", "name": "a.txt", "size": 3, "md5": a_md5}
            }
        if code == "subid":
            return {
                "data": {"id": "subid", "type": "folder", "children": {}},
                "metadata": {"hasNextPage": False},
            }
        return {
            "data": {
                "type": "folder",
                "children": {
                    "x": {
                        "id": "id-a-txt",
                        "type": "file",
                        "name": "a.txt",
                        "size": 3,
                        "md5": a_md5,
                    },
                    "y": {"id": "subid", "type": "folder", "name": "sub"},
                },
            },
            "metadata": {"hasNextPage": False},
        }

    monkeypatch.setattr(c_ut, "info", fake_ut_info)
    job_ut = tmp_path / "job_ut"
    partial = c_ut.upload_tree(ut_src, "destfld", job_ut, workers=1, journal_backend="sqlite")
    assert partial["failed"] == 1
    assert partial["error"]["code"] == "INTEGRITY_ERROR"

    resumed = c_ut.upload_tree(
        ut_src, "destfld", job_ut, resume=True, reconcile=True, workers=2, journal_backend="sqlite"
    )
    assert resumed["completed"] == 2
