"""Synthetic credentials and temporary paths only; no service access."""

import os
from unittest.mock import Mock

from gofile_tool.cli import engine


def test_force_failed_initialization_preserves_existing_token(tmp_path, monkeypatch):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    path = tmp_path / "token"
    path.write_text("fixture-old-secret\n")
    monkeypatch.setattr(engine.runner, "Gofile", Mock(side_effect=ValueError("bad config")))
    envelope, code, _ = engine.run(["doctor", "--export-token", str(path), "--force"])
    assert code == 2 and not envelope["ok"]
    assert path.read_text() == "fixture-old-secret\n"


def test_force_rejects_symlink_without_touching_referent(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "fixture-new")
    target = tmp_path / "actual"
    target.write_text("keep-this-file")
    link = tmp_path / "link"
    if os.name == "nt":
        # Simulate the platform predicate without requiring symlink privileges.
        link.write_text("fixture-placeholder")
        monkeypatch.setattr(os.path, "islink", lambda path: True)
    else:
        link.symlink_to(target)
    envelope, code, _ = engine.run(["schema", "--export-token", str(link), "--force"])
    assert code == 2 and envelope["error"]["code"] == "UNSAFE_PATH"
    assert target.read_text() == "keep-this-file"
    if os.name != "nt":
        assert link.is_symlink()


def test_force_replace_failure_keeps_original(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "fixture-new")
    path = tmp_path / "token"
    path.write_text("fixture-original\n")
    monkeypatch.setattr(os, "replace", Mock(side_effect=OSError("disk error")))
    envelope, code, _ = engine.run(["schema", "--export-token", str(path), "--force"])
    assert code == 6 and not envelope["ok"]
    assert path.read_text() == "fixture-original\n"
    assert list(tmp_path.iterdir()) == [path]


def test_cleanup_failure_is_reported_without_disclosing_path(tmp_path, monkeypatch):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    path = tmp_path / "sensitive-name"
    monkeypatch.setattr(engine.runner, "Gofile", Mock(side_effect=ValueError("bad config")))
    monkeypatch.setattr(os, "unlink", Mock(side_effect=OSError("denied")))
    envelope, code, _ = engine.run(["doctor", "--export-token", str(path), "--force"])
    assert code == 2
    assert any("remove" in warning.lower() for warning in envelope["warnings"])
    assert all(str(tmp_path) not in warning for warning in envelope["warnings"])


def test_create_only_token_collision_has_specific_safe_message(tmp_path, monkeypatch):
    path = tmp_path / "guest.token"
    path.write_text("fixture-existing-token\n")
    envelope, code, _ = engine.run(["guest", "--export-token", str(path), "--json"])
    assert code == 2 and envelope["error"]["code"] == "COLLISION"
    message = envelope["error"]["message"]
    assert "--export-token" in message and "--force" in message
    assert "fixture-existing-token" not in message
    assert path.read_text() == "fixture-existing-token\n"


def test_force_export_mode_is_private_and_complete(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "fixture-new")
    path = tmp_path / "token"
    path.write_text("fixture-old")
    envelope, code, _ = engine.run(["schema", "--export-token", str(path), "--force"])
    assert code == 0 and envelope["ok"]
    assert path.read_text() == "fixture-new\n"
    if os.name == "posix":
        assert path.stat().st_mode & 0o077 == 0


def test_partial_os_writes_are_retried(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "fixture-new")
    path = tmp_path / "token"
    path.write_text("fixture-old")
    original = os.write
    monkeypatch.setattr(os, "write", lambda fd, payload: original(fd, payload[:2]))
    envelope, code, _ = engine.run(["schema", "--export-token", str(path), "--force"])
    assert code == 0 and envelope["ok"]
    assert path.read_text() == "fixture-new\n"


def test_zero_length_write_preserves_old_token(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "fixture-new")
    path = tmp_path / "token"
    path.write_text("fixture-old")
    monkeypatch.setattr(os, "write", lambda fd, payload: 0)
    envelope, code, _ = engine.run(["schema", "--export-token", str(path), "--force"])
    assert code == 6 and not envelope["ok"]
    assert path.read_text() == "fixture-old"
    assert list(tmp_path.iterdir()) == [path]


def test_second_replacement_failure_keeps_first_complete_token(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "fixture-first")
    path = tmp_path / "token"
    path.write_text("fixture-old")
    replace = os.replace
    calls = []

    def replace_once(source, destination):
        calls.append(1)
        if len(calls) == 2:
            raise OSError("replace failure")
        replace(source, destination)

    def execute(client, args, password, envelope):
        client.token_callback("fixture-second")
        return {}

    monkeypatch.setattr(os, "replace", replace_once)
    monkeypatch.setattr(engine.runner, "execute", execute)
    envelope, code, _ = engine.run(["schema", "--export-token", str(path), "--force"])
    assert code == 6 and not envelope["ok"]
    assert path.read_text() == "fixture-first\n"
    assert list(tmp_path.iterdir()) == [path]


def test_force_export_directory_is_rejected_before_client_creation(tmp_path, monkeypatch):
    client = Mock()
    monkeypatch.setattr(engine.runner, "Gofile", client)
    envelope, code, _ = engine.run(["schema", "--export-token", str(tmp_path), "--force"])
    assert code == 2 and not envelope["ok"]
    client.assert_not_called()


def test_force_export_rejects_nonregular_target_before_mutation(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "fixture-new")
    path = tmp_path / "synthetic-special-file"
    path.write_text("keep")
    original_isfile = os.path.isfile
    monkeypatch.setattr(
        os.path,
        "isfile",
        lambda candidate: False if str(candidate) == str(path) else original_isfile(candidate),
    )
    envelope, code, _ = engine.run(["schema", "--export-token", str(path), "--force"])
    assert code == 2 and envelope["error"]["code"] == "UNSAFE_PATH"
    assert path.read_text() == "keep"
