"""Upload tree branches: parallel failures, first-error race, and a clean parallel run."""

from __future__ import annotations

import hashlib
import threading as _th
import time
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import Gofile, GofileError


def test_upload_tree_parallel_failures_and_race(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 11. upload_tree.py with workers=2: parallel error + skip (334, 340, 357, 368-380)
    # and resume with pending_items == [] (373->376):
    ut2_src = tmp_path / "ut2_src"
    ut2_src.mkdir()
    for idx in range(6):
        (ut2_src / f"f{idx}.txt").write_bytes(f"v{idx}".encode())

    c_ut2 = Gofile(token="tok", auth_mode="api")
    monkeypatch.setattr(
        c_ut2,
        "info",
        lambda code, **kw: (
            {
                "data": {
                    "id": code,
                    "type": "file",
                    "name": f"{code[3:]}.txt",
                    "size": 2,
                    "md5": hashlib.md5(f"v{code[-1]}".encode(), usedforsecurity=False).hexdigest(),
                }
            }
            if code.startswith("id-")
            else {"data": {"type": "folder", "children": {}}, "metadata": {"hasNextPage": False}}
        ),
    )

    # Run 1 (workers=2): unverified remote triggers INTEGRITY_ERROR & sibling worker cancellation:
    def fail_parallel_ut(path: Path, **kw: Any) -> dict[str, Any]:
        time.sleep(0.02)
        return {"file_id": "bad", "sha256": "wrong", "verified_remote": False}

    monkeypatch.setattr(c_ut2, "upload", fail_parallel_ut)
    r_fail = c_ut2.upload_tree(ut2_src, "dest2", tmp_path / "j_ut2_fail", workers=2)
    assert r_fail["failed"] == 1 and r_fail["error"]["code"] == "INTEGRITY_ERROR"

    gate = _th.Barrier(2)

    def race_first_error(path: Path, **kw: Any) -> dict[str, Any]:
        try:
            gate.wait(timeout=0.2)
        except Exception:
            pass
        raise GofileError("NETWORK_ERROR", "parallel fail")

    monkeypatch.setattr(c_ut2, "upload", race_first_error)
    r_fail2 = c_ut2.upload_tree(ut2_src, "dest2", tmp_path / "j_ut2_race", workers=2)
    assert r_fail2["failed"] == 1

    # Run 2 (workers=2): succeed all 6 files, then resume again with workers=2 so pending_items == []!
    def ok_parallel_ut(path: Path, **kw: Any) -> dict[str, Any]:
        p = Path(path)
        raw_b = p.read_bytes()
        stem = p.stem  # f0..f5
        return {
            "file_id": f"id-{stem}",
            "sha256": hashlib.sha256(raw_b).hexdigest(),
            "md5": hashlib.md5(raw_b, usedforsecurity=False).hexdigest(),
            "verified_remote": True,
        }

    monkeypatch.setattr(c_ut2, "upload", ok_parallel_ut)
    j_ok2 = tmp_path / "j_ut2_ok"
    r_done1 = c_ut2.upload_tree(ut2_src, "dest2", j_ok2, workers=2)
    assert r_done1["failed"] == 0 and r_done1["completed"] == 6
    r_done2 = c_ut2.upload_tree(ut2_src, "dest2", j_ok2, resume=True, workers=2)
    assert r_done2["failed"] == 0 and r_done2["completed"] == 6
