"""No-clobber publication with hard links and on builds that have none."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.filesystem.publish import link_noreplace

POSIX = os.name == "posix"
DIRFD = os.open in os.supports_dir_fd and os.rename in os.supports_dir_fd


def _source(directory: Path) -> Path:
    source = directory / "source"
    source.write_bytes(b"payload")
    return source


def _deny(*args: Any, **kwargs: Any) -> None:
    raise OSError("denied")


def test_hard_link_publishes_and_keeps_the_source(tmp_path: Path) -> None:
    source = _source(tmp_path)
    destination = tmp_path / "destination"
    link_noreplace(source, destination)
    assert destination.read_bytes() == b"payload"
    assert source.read_bytes() == b"payload"
    if POSIX:
        assert os.path.samefile(source, destination)


def test_hard_link_refuses_an_existing_destination(tmp_path: Path) -> None:
    source = _source(tmp_path)
    destination = tmp_path / "destination"
    destination.write_bytes(b"old")
    with pytest.raises(FileExistsError):
        link_noreplace(source, destination)
    assert destination.read_bytes() == b"old"
    assert source.read_bytes() == b"payload"


def test_reservation_publishes_without_os_link(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delattr(os, "link")
    source = _source(tmp_path)
    destination = tmp_path / "destination"
    link_noreplace(source, destination)
    assert destination.read_bytes() == b"payload"
    assert not source.exists()
    assert [path.name for path in tmp_path.iterdir()] == ["destination"]


def test_reservation_refuses_an_existing_destination(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delattr(os, "link")
    source = _source(tmp_path)
    destination = tmp_path / "destination"
    destination.write_bytes(b"old")
    with pytest.raises(FileExistsError):
        link_noreplace(source, destination)
    assert destination.read_bytes() == b"old"
    assert source.read_bytes() == b"payload"


@pytest.mark.skipif(not POSIX, reason="POSIX symbolic links")
def test_reservation_refuses_a_symbolic_link_destination(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delattr(os, "link")
    source = _source(tmp_path)
    target = tmp_path / "target"
    target.write_bytes(b"old")
    destination = tmp_path / "destination"
    destination.symlink_to(target)
    with pytest.raises(FileExistsError):
        link_noreplace(source, destination)
    assert destination.is_symlink()
    assert target.read_bytes() == b"old"
    assert source.read_bytes() == b"payload"


def test_reservation_is_removed_when_the_move_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delattr(os, "link")
    source = _source(tmp_path)
    destination = tmp_path / "destination"
    monkeypatch.setattr(os, "replace", _deny)
    with pytest.raises(OSError, match="denied"):
        link_noreplace(source, destination)
    assert not destination.exists()
    assert source.read_bytes() == b"payload"


def test_reservation_failure_survives_a_failed_cleanup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delattr(os, "link")
    source = _source(tmp_path)
    destination = tmp_path / "destination"
    monkeypatch.setattr(os, "replace", _deny)
    monkeypatch.setattr(os, "unlink", _deny)
    with pytest.raises(OSError, match="denied"):
        link_noreplace(source, destination)
    assert destination.read_bytes() == b""
    assert source.read_bytes() == b"payload"


@pytest.mark.skipif(not DIRFD, reason="descriptor-relative paths")
def test_reservation_supports_directory_descriptors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delattr(os, "link")
    source_dir = tmp_path / "source-dir"
    source_dir.mkdir()
    destination_dir = tmp_path / "destination-dir"
    destination_dir.mkdir()
    (source_dir / "part").write_bytes(b"payload")
    source_fd = os.open(source_dir, os.O_RDONLY)
    destination_fd = os.open(destination_dir, os.O_RDONLY)
    try:
        link_noreplace("part", "final", src_dir_fd=source_fd, dst_dir_fd=destination_fd)
    finally:
        os.close(source_fd)
        os.close(destination_fd)
    assert (destination_dir / "final").read_bytes() == b"payload"
    assert not (source_dir / "part").exists()


def test_cli_engine_imports_without_os_link() -> None:
    """A Python built without `os.link` (Termux on Android) must import the whole CLI."""
    script = (
        "import os\n"
        "if hasattr(os, 'link'):\n"
        "    del os.link\n"
        "import gofile_tool.cli.engine\n"
        "from gofile_tool.transfers.archive import tar_safety\n"
        "print(tar_safety._DIRFD_SUPPORTED)\n"
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    expected = all(
        function in os.supports_dir_fd
        for function in (os.open, os.mkdir, os.stat, os.unlink, os.rename)
    )
    assert result.stdout.strip() == str(expected)
