"""SafeStore leaves no lock litter and `clean-locks` removes stale locks."""

import os
from pathlib import Path

import pytest

from gofile_tool.cli.engine import run as cli_run
from gofile_tool.filesystem.store import SafeStore


def test_zero_litter_locks_and_clean_locks(tmp_path: Path) -> None:
    out = tmp_path / "downloads"
    out.mkdir()
    with SafeStore(out, {"name": "video.mp4"}) as store:
        with store.open(".part", "wb") as fh:
            fh.write(b"payload")
        store.commit()
    # Zero .gft-lock-* files inside the destination folder on POSIX.
    if os.name == "posix":
        assert [p.name for p in out.iterdir()] == ["video.mp4"]

    # CLI cleanup is preview-only until the operator explicitly applies it.
    legacy_lock = out / ".gft-lock-deadbeef"
    legacy_lock.write_bytes(b"")
    env, code, _ = cli_run(["clean-locks", str(out), "--json"])
    assert code == 0 and env["ok"] is True
    assert env["data"]["removed"] == 0 and env["data"]["applied"] is False
    assert str(legacy_lock) in env["data"]["would_remove"]
    assert legacy_lock.exists()

    env, code, _ = cli_run(["clean-locks", str(out), "--apply", "--json"])
    assert code == 0 and env["ok"] is True
    assert env["data"]["removed"] >= 1 and env["data"]["applied"] is True
    assert not legacy_lock.exists()


def test_commit_without_os_link_publishes_by_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delattr(os, "link")
    out = tmp_path / "downloads"
    out.mkdir()
    with SafeStore(out, {"name": "video.mp4"}) as store:
        with store.open(".part", "wb") as fh:
            fh.write(b"payload")
        store.commit()
    assert (out / "video.mp4").read_bytes() == b"payload"
    if os.name == "posix":
        assert [p.name for p in out.iterdir()] == ["video.mp4"]
