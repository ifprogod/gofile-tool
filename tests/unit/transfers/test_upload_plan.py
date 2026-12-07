"""Local planning contracts: no network, bounded scans and no hidden writes."""

import os
from unittest.mock import Mock

import pytest

from gofile_tool.cli.engine import run
from gofile_tool.errors import GofileError
from gofile_tool.transfers.upload_plan import plan_upload


def test_tree_selection(tmp_path):
    (tmp_path / "empty").mkdir()
    (tmp_path / "nested").mkdir()
    (tmp_path / "z.txt").write_bytes(b"zz")
    (tmp_path / "nested/a.txt").write_bytes(b"a")
    (tmp_path / "nested/b.bin").write_bytes(b"bbb")
    result = plan_upload(tmp_path, recursive=True, include="*.txt", exclude="z*", max_size=2)
    assert result["total_bytes"] == 1
    assert result["directories"] == ["empty", "nested"]
    assert result["files"][0]["path"] == "nested/a.txt"
    assert result["files"][0]["source_identity"]["inode"]
    assert result["scanned_entries"] == 6
    assert plan_upload(tmp_path, recursive=True, min_size=99)["total"] == 0


def test_single_file(tmp_path):
    path = tmp_path / "a"
    path.write_bytes(b"abc")
    assert plan_upload(path)["files"][0]["path"] == "a"


@pytest.mark.parametrize(
    "options", [{"max_entries": 0}, {"max_depth": -1}, {"min_size": -1}, {"max_files": 0}]
)
def test_invalid_limits(tmp_path, options):
    with pytest.raises(GofileError):
        plan_upload(tmp_path, **options)


def test_empty_missing_and_directory_source(tmp_path):
    for source in ["", tmp_path / "missing", tmp_path]:
        with pytest.raises(GofileError):
            plan_upload(source)


def test_symlink_root_child_parent(tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "file").write_text("x")
    link = tmp_path / "link"
    link.symlink_to(folder, target_is_directory=True)
    for source in [link, link / "file", tmp_path]:
        with pytest.raises(GofileError, match="symlinks"):
            plan_upload(source, recursive=True)


def test_limits_during_scan(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a/f").write_text("x")
    (tmp_path / "b").write_text("x")
    for limits in [{"max_entries": 1}, {"max_depth": 0}, {"max_files": 1}]:
        with pytest.raises(GofileError):
            plan_upload(tmp_path, recursive=True, **limits)
    assert plan_upload(tmp_path, recursive=True, max_entries=4)["scanned_entries"] == 4


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO is a POSIX special file")
def test_special_file(tmp_path):
    path = tmp_path / "pipe"
    os.mkfifo(path)
    with pytest.raises(GofileError, match="special"):
        plan_upload(path)


def test_cli_dry_run_no_network_or_credential_write(tmp_path, monkeypatch):
    source = tmp_path / "data"
    source.write_text("abc")
    from gofile_tool.client import Gofile

    request = Mock(side_effect=AssertionError("network forbidden"))
    monkeypatch.setattr(Gofile, "new_account", request)
    monkeypatch.setattr(Gofile, "upload", request)
    output = tmp_path / "credentials"
    envelope, code, _ = run(["up", str(source), "--dry-run", "--export-token", str(output)])
    assert code == 0 and envelope["data"]["total_bytes"] == 3
    assert not output.exists()
    request.assert_not_called()


@pytest.mark.parametrize(
    "flags",
    [
        ["--include", "*"],
        ["--exclude", "*"],
        ["--min-size", "1"],
        ["--max-size", "0"],
        ["--max-files", "1"],
    ],
)
def test_cli_rejects_selection_without_recursive(tmp_path, flags):
    result, code, _ = run(["upload", str(tmp_path), *flags])
    assert code == 2
    assert "--dry-run" in result["error"]["message"]
