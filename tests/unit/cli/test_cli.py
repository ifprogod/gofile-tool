import json
import os
from unittest.mock import Mock

import pytest

from gofile_tool import cli, core
from gofile_tool.errors import GofileError

TOKEN = "test-token-not-a-real-secret"


@pytest.mark.parametrize(
    "args", [["download"], ["download", "abc", "--workers", "0"], ["info", "../abc"], ["unknown"]]
)
def test_invalid_cli_json(args, capsys):
    assert cli.main(args) == 2
    j = json.loads(capsys.readouterr().out)
    assert j["ok"] is False


def test_cli_partial_exit(monkeypatch, capsys):
    monkeypatch.setattr(core.Gofile, "download", lambda *a, **k: [{"ok": False}])
    assert cli.main(["download", "abc"]) == 5
    j = json.loads(capsys.readouterr().out)
    assert not j["ok"] and j["data"]["failed"] == 1


def test_cli_info_error_exit(monkeypatch, capsys):
    monkeypatch.setattr(core.Gofile, "info", Mock(side_effect=GofileError("NOT_FOUND", "missing")))
    assert cli.main(["info", "abc"]) == 3
    assert not json.loads(capsys.readouterr().out)["ok"]


def test_secret_from_environment_is_not_emitted(monkeypatch, capsys):
    monkeypatch.setenv("GOFILE_TOKEN", TOKEN)
    monkeypatch.setattr(
        core.Gofile, "info", lambda *a, **k: {"status": "ok", "data": {"type": "file"}}
    )
    assert cli.main(["info", "abc"]) == 0
    out = capsys.readouterr().out
    assert TOKEN not in out and "_token" not in out


def test_token_export_create_only(tmp_path):
    p = tmp_path / "token"
    cli.save_token(p, TOKEN)
    assert p.read_text().strip() == TOKEN
    with pytest.raises(FileExistsError):
        cli.save_token(p, "different")
    if os.name == "posix":
        assert p.stat().st_mode & 0o077 == 0


def test_export_existing_prevents_mutation(tmp_path, monkeypatch, capsys):
    p = tmp_path / "existing"
    p.write_text("keep")
    upload = Mock()
    monkeypatch.setattr(core.Gofile, "upload", upload)
    assert cli.main(["upload", "fixture", "--export-token", str(p)]) != 0
    upload.assert_not_called()
    assert p.read_text() == "keep"
