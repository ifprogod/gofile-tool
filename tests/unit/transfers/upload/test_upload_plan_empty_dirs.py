"""Upload plan: filtered empty directories are pruned, genuine ones are kept."""

from pathlib import Path

from gofile_tool.transfers.upload_plan import plan_upload


def test_filtered_empty_dir_pruned_while_genuine_empty_dir_kept(tmp_path: Path) -> None:
    src = tmp_path / "src"
    (src / "docs").mkdir(parents=True)
    (src / "docs" / "readme.md").write_text("doc")
    (src / "pkg").mkdir()
    (src / "pkg" / "mod.py").write_text("x = 1")
    (src / "empty_dir").mkdir()

    plan = plan_upload(src, recursive=True, include="*.py")
    assert [f["path"] for f in plan["files"]] == ["pkg/mod.py"]
    assert "docs" not in plan["directories"]
    assert "pkg" in plan["directories"]
    assert "empty_dir" in plan["directories"]
