"""CLI commands, engine, supervisor, and skill branches."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import GofileError
from gofile_tool.cli import engine, skill_cli, supervisor


def test_cli_commands_engine_supervisor_and_skill_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pool_file = tmp_path / "pool.tokens"
    pool_file.write_text("tok1\ntok2\n", encoding="utf-8")
    os.chmod(pool_file, 0o600)
    tok_file = tmp_path / "one.token"
    tok_file.write_text("tok1\n", encoding="utf-8")
    os.chmod(tok_file, 0o600)

    # Both --token-file and --token-pool rejected:
    rc = engine.main(
        ["info", "abc", "--token-file", str(tok_file), "--token-pool", str(pool_file), "--json"]
    )
    assert rc == 2

    # Invalid segments / upload-workers / chunk-size:
    assert engine.main(["download", "abc", "--segments", "0", "--json"]) == 2
    assert engine.main(["upload", "abc", "--upload-workers", "0", "--json"]) == 2
    assert engine.main(["pack-upload", "abc", "--chunk-size", "1024", "--json"]) == 2
    capsys.readouterr()

    # _execute_download with segments=2 & _execute_upload with upload_workers/reconcile/sqlite:
    class StubClient:
        token = "tok1"
        warnings: list[str] = []

        def __init__(self, **_: Any) -> None:
            pass

        def download(self, *_: Any, **kw: Any) -> list[dict[str, Any]]:
            assert kw["segments"] == 2
            return [{"file": "a", "ok": True, "size": 1}]

        def upload_tree(self, *_: Any, **kw: Any) -> dict[str, Any]:
            assert kw["workers"] == 4
            assert kw["reconcile"] is True
            assert kw["journal_backend"] == "sqlite"
            return {"files": [], "completed": 0, "failed": 0}

    monkeypatch.setattr(engine.runner, "Gofile", StubClient)
    assert (
        engine.main(
            [
                "download",
                "abc",
                "-o",
                str(tmp_path),
                "--segments",
                "2",
                "--token-pool",
                str(pool_file),
                "--json",
            ]
        )
        == 0
    )
    src_dir = tmp_path / "up_src"
    src_dir.mkdir()
    assert (
        engine.main(
            [
                "upload",
                str(src_dir),
                "--recursive",
                "--folder-id",
                "dest1",
                "--job-dir",
                str(tmp_path / "job"),
                "--upload-workers",
                "4",
                "--reconcile",
                "--journal-backend",
                "sqlite",
                "--token-file",
                str(tok_file),
                "--json",
            ]
        )
        == 0
    )
    capsys.readouterr()

    # stream-download to '-' success & failure in engine.main:
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_download",
        lambda *a, **k: {"ok": True, "size": 0},
    )
    assert engine.main(["stream-download", "abc", "-o", "-"]) == 0
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_download",
        lambda *a, **k: (_ for _ in ()).throw(GofileError("NOT_FOUND", "missing")),
    )
    assert engine.main(["stream-download", "abc", "-o", "-"]) == 3
    err_out = capsys.readouterr().err
    assert '"NOT_FOUND"' in err_out

    # supervisor: --token-stdin conflict with stream-upload, plus stream-download pass-through:
    monkeypatch.setattr(
        sys, "argv", ["gft", "stream-upload", "--name", "a.bin", "--token-stdin", "--json"]
    )
    with pytest.raises(SystemExit) as se1:
        supervisor.entrypoint()
    assert se1.value.code == 2

    monkeypatch.setattr(engine, "main", lambda argv: 0)
    monkeypatch.setattr(sys, "argv", ["gft", "stream-download", "abc", "-o", "-"])
    with pytest.raises(SystemExit) as se2:
        supervisor.entrypoint()
    assert se2.value.code == 0
    capsys.readouterr()

    # skill_cli edge cases:
    assert skill_cli.skill_main(["show", "--json"]) == 0
    out_skills = tmp_path / "installed_skills"
    assert skill_cli.skill_main(["install", "-o", str(out_skills), "--json"]) == 0
    assert skill_cli.skill_main(["install", "-o", str(out_skills), "--json"]) == 2
    capsys.readouterr()

    file_not_dir = tmp_path / "not_a_dir"
    file_not_dir.write_text("x", encoding="utf-8")
    with pytest.raises(GofileError) as sk_err1:
        skill_cli.install_skill(file_not_dir)
    assert sk_err1.value.code == "UNSAFE_PATH"

    sym_parent = tmp_path / "sym_skills"
    sym_parent.mkdir()
    (sym_parent / "gofile-tool").symlink_to(out_skills)
    with pytest.raises(GofileError) as sk_err2:
        skill_cli.install_skill(sym_parent, force=True)
    assert sk_err2.value.code == "UNSAFE_PATH"

    fake_skill_root = tmp_path / "broken_skill"
    fake_skill_root.mkdir()
    monkeypatch.setattr(skill_cli, "_skill_root", lambda: fake_skill_root)
    with pytest.raises(GofileError):
        skill_cli.validate_bundled_skill()
    for rel in skill_cli._SKILL_FILES:
        p = fake_skill_root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# ok\n", encoding="utf-8")
    with pytest.raises(GofileError):
        skill_cli.validate_bundled_skill()


def test_rejected_frontend_arguments_still_name_the_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An envelope for a rejected argument set reports the command it came from."""
    from gofile_tool.cli.supervisor.entry import _known_command

    assert _known_command([]) is None
    assert _known_command(["--json", "queue"]) is None
    assert _known_command(["q"]) == "queue"
    assert _known_command(["sk"]) == "skill"
    assert _known_command(["upload"]) == "upload"
    assert _known_command(["not-a-command"]) is None

    monkeypatch.setattr(sys, "argv", ["gft", "skill", "bogus", "--json"])
    with pytest.raises(SystemExit) as rejected:
        supervisor.entrypoint()
    assert rejected.value.code == 2
    envelope = __import__("json").loads(capsys.readouterr().out)
    assert envelope["command"] == "skill"
    assert envelope["error"]["code"] == "INVALID_INPUT"

    monkeypatch.setattr(sys, "argv", ["gft", "q", "--poll-interval", "fast", "--json"])
    with pytest.raises(SystemExit) as rejected_queue:
        supervisor.entrypoint()
    assert rejected_queue.value.code == 2
    queued = __import__("json").loads(capsys.readouterr().out)
    assert queued["command"] == "queue"


def test_skill_list_reports_sizes_and_digests(capsys: pytest.CaptureFixture[str]) -> None:
    """`gft skill list` describes the bundled files without a network call."""
    import json

    assert skill_cli.skill_main(["list", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "skill"
    files = payload["data"]["files"]
    assert [entry["file"] for entry in files][0] == "SKILL.md"
    assert all(entry["present"] and entry["bytes"] and entry["sha256"] for entry in files)
    assert payload["data"]["missing"] == []


def test_skill_list_reports_a_missing_bundled_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A truncated bundle is reported by name instead of raising mid-list."""
    import json

    root = tmp_path / "skill"
    root.mkdir()
    (root / "SKILL.md").write_text("---\n", encoding="utf-8")
    monkeypatch.setattr(skill_cli, "_skill_root", lambda: root)
    assert skill_cli.skill_main(["list", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    missing = payload["data"]["missing"]
    assert "references/limits-and-contracts.md" in missing
    entry = next(item for item in payload["data"]["files"] if item["file"] in missing)
    assert entry["present"] is False and entry["sha256"] is None
