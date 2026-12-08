"""Upload plan: nested empty directories survive an include filter."""

from __future__ import annotations

from pathlib import Path

import pytest

from gofile_tool.transfers.upload_plan import plan_upload


def test_plan_upload_keeps_nested_empty_directories_under_a_filter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # Nested empty directory under --include filter:
    src = tmp_path / "plan_src"
    (src / "a" / "b" / "empty").mkdir(parents=True)
    (src / "keep.jpg").write_bytes(b"img")
    plan = plan_upload(src, recursive=True, include="*.jpg")
    assert "a" in plan["directories"]
    assert "a/b" in plan["directories"]
    assert "a/b/empty" in plan["directories"]
