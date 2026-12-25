"""Extended command dispatch: dispatch, crypto, batch, and the command table."""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.cli import extended_commands
from gofile_tool.cli.parser import build_parser
from gofile_tool.errors import GofileError


def test_clean_locks_dispatch_defaults_to_preview(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, bool]] = []

    def clean_locks(target: str, *, apply: bool) -> dict[str, Any]:
        calls.append((target, apply))
        return {"applied": apply}

    monkeypatch.setattr("gofile_tool.cli.extended_commands.dispatch.clean_idle_locks", clean_locks)
    target = str(tmp_path)
    preview = Namespace(cmd="clean-locks", target=target)
    assert extended_commands.execute_extended(object(), preview, None) == {"applied": False}
    apply = Namespace(cmd="clean-locks", target=target, apply=True)
    assert extended_commands.execute_extended(object(), apply, None) == {"applied": True}
    assert calls == [(target, False), (target, True)]


def test_cleanup_dispatch_defaults_to_preview(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from gofile_tool.cli.expansion_handlers import dispatch_local

    calls: list[tuple[object, bool, float]] = []
    journal_calls: list[tuple[bool, float]] = []

    def cleanup(target: object, *, apply: bool, older_than: float) -> dict[str, Any]:
        calls.append((target, apply, older_than))
        return {"applied": apply, "older_than": older_than, "removed": 0}

    def journals(*, apply: bool, older_than: float) -> dict[str, Any]:
        journal_calls.append((apply, older_than))
        return {"applied": apply, "older_than": older_than, "removed": 0}

    monkeypatch.setattr("gofile_tool.jobs.temp_downloads.cleanup.cleanup_temp_dirs", cleanup)
    monkeypatch.setattr("gofile_tool.jobs.temp_downloads.cleanup.cleanup_resume_journals", journals)
    target = str(tmp_path)
    preview = dispatch_local(Namespace(cmd="cleanup", target=target, older_than=3600))
    assert preview["applied"] is False and preview["older_than"] == 3600.0
    assert preview["resume_journals"]["older_than"] == 2592000.0
    applied = dispatch_local(Namespace(cmd="cleanup", target=target, apply=True))
    assert applied["applied"] is True and applied["older_than"] == 86400.0
    custom = dispatch_local(
        Namespace(cmd="cleanup", target=target, apply=False, resume_older_than=1234)
    )
    assert custom["resume_journals"]["older_than"] == 1234.0
    assert calls == [(target, False, 3600.0), (target, True, 86400.0), (target, False, 86400.0)]
    assert journal_calls == [(False, 2592000.0), (True, 2592000.0), (False, 1234.0)]


def test_extended_dispatch_branches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: dict[str, Any] = {}

    def record(name: str) -> Any:
        def handler(*args: Any, **kwargs: Any) -> dict[str, Any]:
            calls[name] = kwargs
            return {"ok": True}

        return handler

    monkeypatch.setattr("gofile_tool.transfers.pack.pack_upload", record("pack_upload"))
    monkeypatch.setattr("gofile_tool.transfers.pack.pack_download", record("pack_download"))
    monkeypatch.setattr("gofile_tool.transfers.archive.archive_upload", record("archive_upload"))
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.archive_download", record("archive_download")
    )
    monkeypatch.setattr("gofile_tool.transfers.sync.sync_push", record("sync_push"))
    monkeypatch.setattr(
        "gofile_tool.transfers.sync.sync_bidirectional",
        lambda *a, **k: {"ok": True},
    )

    monkeypatch.setenv("SIGN_KEY", "ab" * 32)
    args = build_parser().parse_args(
        [
            "pack-upload",
            str(tmp_path),
            "--folder-id",
            "f",
            "--parity-shards",
            "2",
            "--sign-key-env",
            "SIGN_KEY",
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert calls["pack_upload"]["parity_shards"] == 2
    assert calls["pack_upload"]["sign_private_key"] == "ab" * 32

    monkeypatch.delenv("SIGN_KEY", raising=False)
    with pytest.raises(GofileError, match="--sign-key-env"):
        extended_commands.execute_extended(object(), args, None)

    args = build_parser().parse_args(
        [
            "pack-download",
            "code",
            "--direct-unpack",
            "--verify-pubkey",
            "cd" * 32,
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert calls["pack_download"]["direct_unpack"] is True
    assert calls["pack_download"]["verify_pubkey"] == "cd" * 32

    args = build_parser().parse_args(
        [
            "archive-upload",
            str(tmp_path),
            "--folder-id",
            "f",
            "--archive-compression",
            "none",
        ]
    )
    guest = type("Guest", (), {"token": "t"})()
    assert extended_commands.execute_extended(guest, args, None) == {"ok": True}
    assert calls["archive_upload"]["with_index"] is True

    args = build_parser().parse_args(
        [
            "archive-upload",
            str(tmp_path),
            "--folder-id",
            "f",
            "--archive-compression",
            "zstd",
            "--kdf",
            "argon2id",
            "--recipient-pubkey",
            "ef" * 32,
        ]
    )
    assert extended_commands.execute_extended(guest, args, None) == {"ok": True}
    assert calls["archive_upload"]["compression"] == "zstd"
    assert calls["archive_upload"]["kdf"] == "argon2id"
    assert calls["archive_upload"]["recipient_pubkey"] == "ef" * 32

    monkeypatch.setenv("IDENTITY", "11" * 32)
    args = build_parser().parse_args(["archive-download", "code", "--identity-key-env", "IDENTITY"])
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert calls["archive_download"]["private_key"] == "11" * 32
    monkeypatch.delenv("IDENTITY", raising=False)
    with pytest.raises(GofileError, match="--identity-key-env"):
        extended_commands.execute_extended(object(), args, None)

    args = build_parser().parse_args(
        ["sync", str(tmp_path), "--folder-id", "f", "--hash-cache", str(tmp_path / "h.db")]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert calls["sync_push"]["hash_cache"] == str(tmp_path / "h.db")

    args = build_parser().parse_args(
        ["sync", str(tmp_path), "--folder-id", "f", "--bidirectional", "--pull"]
    )
    with pytest.raises(GofileError, match="cannot be combined"):
        extended_commands.execute_extended(object(), args, None)
    args = build_parser().parse_args(["sync", str(tmp_path), "--bidirectional"])
    with pytest.raises(GofileError, match="requires --folder-id"):
        extended_commands.execute_extended(object(), args, None)


def test_extended_crypto_and_batch_branches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    crypto_calls: dict[str, Any] = {}

    def record_crypto(name: str) -> Any:
        def handler(*args: Any, **kwargs: Any) -> dict[str, Any]:
            crypto_calls[name] = (args, kwargs)
            return {"ok": True}

        return handler

    monkeypatch.setattr(
        "gofile_tool.transfers.crypto.encrypt_filename",
        lambda name, secret: f"enc-{name}",
    )
    monkeypatch.setattr("gofile_tool.transfers.crypto.encrypt_file", record_crypto("encrypt"))
    monkeypatch.setattr("gofile_tool.transfers.crypto.decrypt_file", record_crypto("decrypt"))
    monkeypatch.setenv("PASSPHRASE", "pw")
    monkeypatch.setenv("IDENTITY", "22" * 32)

    args = build_parser().parse_args(
        [
            "encrypt",
            str(tmp_path / "f"),
            "-o",
            str(tmp_path / "out"),
            "--key-env",
            "PASSPHRASE",
            "--encrypt-filenames",
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert str(crypto_calls["encrypt"][0][1]).endswith("enc-out")

    args = build_parser().parse_args(
        [
            "encrypt",
            str(tmp_path / "f"),
            "-o",
            str(tmp_path / "out2"),
            "--recipient-pubkey",
            "44" * 32,
            "--encrypt-filenames",
        ]
    )
    with pytest.raises(GofileError, match="--encrypt-filenames requires"):
        extended_commands.execute_extended(object(), args, None)

    args = build_parser().parse_args(
        [
            "encrypt",
            str(tmp_path / "f"),
            "--key-env",
            "PASSPHRASE",
            "--kdf",
            "argon2id",
            "--recipient-pubkey",
            "33" * 32,
            "-o",
            str(tmp_path / "out3"),
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert crypto_calls["encrypt"][1]["kdf"] == "argon2id"

    args = build_parser().parse_args(["decrypt", str(tmp_path / "f"), "-o", str(tmp_path / "dec1")])
    with pytest.raises(GofileError, match="decrypt requires"):
        extended_commands.execute_extended(object(), args, None)
    args = build_parser().parse_args(
        [
            "decrypt",
            str(tmp_path / "f"),
            "--key-env",
            "PASSPHRASE",
            "-o",
            str(tmp_path / "dec2"),
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    args = build_parser().parse_args(
        [
            "decrypt",
            str(tmp_path / "f"),
            "--identity-key-env",
            "IDENTITY",
            "-o",
            str(tmp_path / "dec3"),
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert crypto_calls["decrypt"][1]["private_key"] == "22" * 32

    target_file = tmp_path / "targets.txt"
    target_file.write_text("abc\n", encoding="utf-8")
    downloads: list[dict[str, Any]] = []

    class BatchClient:
        def download(self, code: str, outdir: Path, **kwargs: Any) -> list[dict[str, Any]]:
            downloads.append(kwargs)
            return [{"ok": True}]

    args = build_parser().parse_args(
        [
            "batch",
            str(target_file),
            "--segments",
            "2",
            "--resume-segments",
        ]
    )
    result = extended_commands.execute_extended(BatchClient(), args, None)
    assert result["failed"] == 0
    assert downloads[0]["segments"] == 2
    assert downloads[0]["resume_segments"] is True


def test_extended_dispatch_table(monkeypatch: pytest.MonkeyPatch) -> None:
    handlers = {
        "keygen": "run_keygen_command",
        "sign": "run_sign_command",
        "verify-sig": "run_verify_sig_command",
        "pack-inspect": "run_pack_inspect_command",
        "pack-heal": "run_pack_heal_command",
        "archive-extract": "run_archive_extract_command",
        "repo": "run_repo_command",
        "lifecycle": "run_lifecycle_command",
        "watch": "run_watch_command",
        "git-lfs": "run_git_lfs_command",
        "serve": "run_serve_command",
        "tui": "run_tui_command",
    }
    calls: list[str] = []
    for command, handler in handlers.items():
        monkeypatch.setattr(
            f"gofile_tool.cli.command_handlers.{handler}",
            lambda *a, _command=command, **k: calls.append(_command) or {"cmd": _command},
        )
    for command in handlers:
        args = Namespace(
            cmd=command,
            include=None,
            exclude=None,
            min_size=0,
            max_size=None,
            max_files=0,
            target=None,
            out=".",
            workers=1,
        )
        assert extended_commands.execute_extended(object(), args, None) == {"cmd": command}
    assert calls == list(handlers)
