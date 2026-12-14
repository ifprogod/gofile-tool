"""Key generation: private key mode repair and symlink destination refusal."""

from __future__ import annotations

import json
import os
import stat
from argparse import Namespace
from pathlib import Path

import pytest

from gofile_tool.cli import command_handlers
from gofile_tool.errors import GofileError

POSIX = os.name == "posix"


def test_keygen_force_repairs_existing_private_key_mode(tmp_path: Path) -> None:
    key_path = tmp_path / "identity.json"
    key_path.write_text("stale", encoding="utf-8")
    os.chmod(key_path, 0o644)
    result = command_handlers.run_keygen_command(
        Namespace(out=str(key_path), passphrase_env=None, force=True, key_type="x25519")
    )
    assert result["ok"] is True
    payload = json.loads(key_path.read_text(encoding="utf-8"))
    assert payload["algorithm"] == "x25519"
    assert len(payload["private_key"]) == 64
    if POSIX:
        assert stat.S_IMODE(key_path.stat().st_mode) == 0o600


@pytest.mark.skipif(not POSIX, reason="POSIX symlink semantics")
def test_keygen_refuses_symlink_destination(tmp_path: Path) -> None:
    target = tmp_path / "target.json"
    target.write_text("do not replace", encoding="utf-8")
    link = tmp_path / "link.json"
    link.symlink_to(target)
    with pytest.raises(GofileError, match="symbolic link"):
        command_handlers.run_keygen_command(
            Namespace(out=str(link), passphrase_env=None, force=True, key_type="x25519")
        )
    assert target.read_text(encoding="utf-8") == "do not replace"


def test_keygen_writes_without_os_link(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A build without hard links writes the key file through the reserved-name fallback."""
    monkeypatch.delattr(os, "link")
    key_path = tmp_path / "identity.json"
    result = command_handlers.run_keygen_command(
        Namespace(out=str(key_path), passphrase_env=None, force=False, key_type="x25519")
    )
    assert result["ok"] is True
    assert json.loads(key_path.read_text(encoding="utf-8"))["algorithm"] == "x25519"
    assert list(tmp_path.glob("*.tmp")) == []
    with pytest.raises(GofileError) as collision:
        command_handlers.run_keygen_command(
            Namespace(out=str(key_path), passphrase_env=None, force=False, key_type="x25519")
        )
    assert collision.value.code == "COLLISION"
