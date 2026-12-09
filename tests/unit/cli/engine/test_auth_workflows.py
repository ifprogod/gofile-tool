"""Credential workflows use synthetic tokens only; no Gofile calls."""

import json
import os
from unittest.mock import Mock

import pytest

from gofile_tool import core
from gofile_tool.cli import engine, supervisor
from gofile_tool.errors import GofileError

TOKEN = "fixture-account-token"
ROOT = "12345678-1234-1234-1234-123456789abc"


def test_guest_creates_and_saves_once_without_existing_account(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "previous-fixture-token")

    def mint(client, **kwargs):
        assert client.token is None
        client.token, client.root = TOKEN, ROOT
        client.token_callback(TOKEN)
        return True

    monkeypatch.setattr(core.Gofile, "new_account", mint)
    dest = tmp_path / "guest.key"
    result, code, _ = engine.run(["guest", "--export-token", str(dest), "--auth-mode", "api"])
    assert code == 0 and result["ok"] and result["data"]["kind"] == "guest"
    assert TOKEN not in json.dumps(result)
    assert dest.read_text().strip() == TOKEN
    if os.name == "posix":
        assert dest.stat().st_mode & 0o077 == 0


def test_guest_requires_export_before_network(tmp_path, monkeypatch):
    mint = Mock()
    monkeypatch.setattr(core.Gofile, "new_account", mint)
    env, code, _ = engine.run(["guest"])
    assert code == 2 and not env["ok"]
    mint.assert_not_called()


def test_guest_does_not_accept_token_flags(tmp_path, monkeypatch):
    mint = Mock()
    monkeypatch.setattr(core.Gofile, "new_account", mint)
    dest = tmp_path / "out"
    key = tmp_path / "existing.token"
    key.write_text(TOKEN)
    key.chmod(0o600)
    env, code, _ = engine.run(["guest", "--export-token", str(dest), "--token-file", str(key)])
    assert code == 2 and not dest.exists()
    mint.assert_not_called()


def test_login_validates_before_saving_token(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", TOKEN)
    calls = []

    def manage(client, action, target, **kwargs):
        calls.append((client.token, action, target))
        return {"status": "ok", "data": {"tier": "standard", "token": TOKEN}}

    monkeypatch.setattr(core.Gofile, "manage", manage)
    dest = tmp_path / "account.key"
    result, code, _ = engine.run(["login", "--export-token", str(dest)])
    assert code == 0 and result["data"]["authenticated"]
    assert calls == [(TOKEN, "account", None)] and dest.read_text().strip() == TOKEN
    assert TOKEN not in json.dumps(result)


def test_failed_login_removes_empty_export_and_preserves_old_on_force(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", TOKEN)
    monkeypatch.setattr(
        core.Gofile, "manage", Mock(side_effect=GofileError("ACCESS_DENIED", "denied"))
    )
    dest = tmp_path / "key"
    result, code, _ = engine.run(["login", "--export-token", str(dest)])
    assert code == 3 and result["error"]["code"] == "ACCESS_DENIED" and not dest.exists()
    dest.write_text("original")
    result, code, _ = engine.run(["login", "--export-token", str(dest), "--force"])
    assert code == 3 and dest.read_text() == "original"


def test_token_file_reuse_and_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "other-fixture-token")
    key = tmp_path / "key"
    key.write_text(TOKEN + "\n")
    key.chmod(0o600)
    tokens = []
    monkeypatch.setattr(
        core.Gofile, "info", lambda client, *args, **kwargs: tokens.append(client.token) or {}
    )
    env, code, _ = engine.run(["info", "abc", "--token-file", str(key)])
    assert code == 0 and env["ok"] and tokens == [TOKEN]
    assert TOKEN not in json.dumps(env)


@pytest.mark.parametrize("content", ["", "abc\nsecond", "bad\tvalue", "x" * 8193])
def test_token_file_rejects_malformed_content(tmp_path, monkeypatch, content):
    key = tmp_path / "key"
    key.write_text(content)
    key.chmod(0o600)
    client = Mock()
    monkeypatch.setattr(engine.runner, "Gofile", client)
    env, code, _ = engine.run(["info", "abc", "--token-file", str(key)])
    assert code == 2 and not env["ok"]
    client.assert_not_called()


def test_token_file_rejects_symlink_and_public_permissions(tmp_path, monkeypatch):
    key = tmp_path / "key"
    key.write_text(TOKEN)
    key.chmod(0o644)
    env, code, _ = engine.run(["info", "abc", "--token-file", str(key)])
    if os.name == "posix":
        assert code == 2 and env["error"]["code"] == "UNSAFE_PATH"
        key.chmod(0o600)
        link = tmp_path / "link"
        link.symlink_to(key)
        env, code, _ = engine.run(["info", "abc", "--token-file", str(link)])
        assert code != 0


def test_token_sources_conflict_before_side_effect(tmp_path):
    output = tmp_path / "out"
    env, code, _ = engine.run(["login", "--token-file", "unused", "--export-token", str(output)])
    assert code == 2 and not output.exists()


def test_supervisor_hidden_prompt_sends_token_only_via_worker_stdin(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    monkeypatch.setattr(
        supervisor.sys, "argv", ["gft", "login", "--export-token", str(tmp_path / "key"), "--json"]
    )
    monkeypatch.setattr(supervisor.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("getpass.getpass", lambda prompt: TOKEN)
    captured = []

    def watch(cmd, payload, deadline, *, env=None):
        captured.append((cmd, json.loads(payload), env))
        return (
            json.dumps({"ok": True, "command": "login", "data": {}, "error": None, "warnings": []}),
            "",
            0,
        )

    monkeypatch.setattr(supervisor.entry, "watch", watch)
    with pytest.raises(SystemExit) as status:
        supervisor.entrypoint()
    assert status.value.code == 0
    cmd, sent, child_env = captured[0]
    assert TOKEN not in json.dumps(cmd)
    assert TOKEN not in json.dumps(sent["argv"])
    assert sent["token"] == TOKEN
    assert child_env.get("GOFILE_TOKEN") != TOKEN
    assert TOKEN not in " ".join(supervisor.sys.argv)
    assert TOKEN not in capsys.readouterr().out


def test_auth_commands_reject_target_before_network(tmp_path):
    env, code, _ = engine.run(["guest", "unexpected", "--export-token", str(tmp_path / "key")])
    assert code == 2 and not env["ok"]


def test_engine_login_requires_token(tmp_path, monkeypatch):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    env, code, _ = engine.run(["login", "--export-token", str(tmp_path / "key")])
    assert code == 3 and env["error"]["code"] == "AUTH_REQUIRED"
    assert not (tmp_path / "key").exists()


def test_token_file_rejects_directory_and_nonascii(tmp_path):
    from gofile_tool.authentication.token_file import read_token_file

    with pytest.raises(GofileError) as failure:
        read_token_file(str(tmp_path))
    assert failure.value.code == "UNSAFE_PATH"
    path = tmp_path / "invalid"
    path.write_bytes(b"\xff")
    path.chmod(0o600)
    with pytest.raises(GofileError) as failure:
        read_token_file(str(path))
    assert failure.value.code == "INVALID_INPUT"


def test_supervisor_rejects_login_without_tty(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    monkeypatch.setattr(
        supervisor.sys, "argv", ["gft", "login", "--export-token", str(tmp_path / "key"), "--json"]
    )
    monkeypatch.setattr(supervisor.sys.stdin, "isatty", lambda: False)
    with pytest.raises(SystemExit) as status:
        supervisor.entrypoint()
    assert status.value.code == 3
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "AUTH_REQUIRED"


@pytest.mark.parametrize("secret", ["", "bad value"])
def test_supervisor_rejects_bad_interactive_token(monkeypatch, capsys, tmp_path, secret):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    monkeypatch.setattr(
        supervisor.sys, "argv", ["gft", "login", "--export-token", str(tmp_path / "key"), "--json"]
    )
    monkeypatch.setattr(supervisor.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("getpass.getpass", lambda prompt: secret)
    with pytest.raises(SystemExit) as status:
        supervisor.entrypoint()
    assert status.value.code == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "INVALID_INPUT"


def test_supervisor_rejects_prompt_that_cannot_hide_input(monkeypatch, capsys, tmp_path):
    import getpass

    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    monkeypatch.setattr(
        supervisor.sys, "argv", ["gft", "login", "--export-token", str(tmp_path / "key"), "--json"]
    )
    monkeypatch.setattr(supervisor.sys.stdin, "isatty", lambda: True)

    def unsafe_prompt(prompt):
        raise getpass.GetPassWarning("no echo control")

    monkeypatch.setattr(getpass, "getpass", unsafe_prompt)
    with pytest.raises(SystemExit) as status:
        supervisor.entrypoint()
    assert status.value.code == 3
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "AUTH_REQUIRED"


def test_guest_token_file_upload_download_delete_fixture(tmp_path, monkeypatch, fake_service):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    _, state = fake_service
    key = tmp_path / "guest.key"
    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0 and created["ok"] and key.read_text().strip() == "guest-test-token"
    local = tmp_path / "sample.bin"
    local.write_bytes(b"synthetic fixture data")
    up, code, _ = engine.run(["upload", str(local), "--token-file", str(key), "--auth-mode", "api"])
    assert code == 0 and up["ok"] and up["data"]["verified_remote"]
    fid = up["data"]["file_id"]
    dest = tmp_path / "download"
    down, code, _ = engine.run(
        ["download", fid, "--token-file", str(key), "--auth-mode", "api", "-o", str(dest)]
    )
    assert code == 0 and down["ok"] and (dest / (fid + ".bin")).read_bytes() == local.read_bytes()
    deleted, code, _ = engine.run(
        ["delete", fid, "--token-file", str(key), "--auth-mode", "api", "--yes"]
    )
    assert code == 0 and deleted["ok"] and state["deleted"] == [fid]
    assert "guest-test-token" not in json.dumps([created, up, down, deleted])


@pytest.mark.parametrize("command", ["upload", "up", "download", "dl", "batch"])
def test_transfer_cli_default_deadline_is_longer(command):
    from gofile_tool.cli.parser import build_parser, configure_deadline

    args = build_parser().parse_args([command, "fixture"])
    configure_deadline(args)
    assert args.deadline == 7200


def test_nontransfer_and_explicit_deadline_stay_unchanged():
    from gofile_tool.cli.parser import build_parser, configure_deadline

    parser = build_parser()
    other = parser.parse_args(["account"])
    configure_deadline(other)
    assert other.deadline == 300
    selected = parser.parse_args(["upload", "file", "--deadline", "7"])
    configure_deadline(selected)
    assert selected.deadline == 7


@pytest.mark.parametrize("lost", ["token", "callback"])
def test_login_does_not_report_success_if_token_cannot_be_saved(tmp_path, monkeypatch, lost):
    monkeypatch.setenv("GOFILE_TOKEN", TOKEN)

    def manage(client, action, target, **kwargs):
        if lost == "token":
            client.token = None
        else:
            client.token_callback = None
        return {"status": "ok", "data": {}}

    monkeypatch.setattr(core.Gofile, "manage", manage)
    path = tmp_path / "key"
    result, code, _ = engine.run(["login", "--export-token", str(path)])
    assert code == 6 and result["error"]["code"] == "INTERNAL_ERROR" and not path.exists()


def test_supervisor_reads_token_stdin_and_forwards_over_worker_stdin_only(
    monkeypatch, capsys, tmp_path
):
    from io import StringIO

    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    monkeypatch.setattr(
        supervisor.sys, "argv", ["gft", "info", "fixture", "--token-stdin", "--json"]
    )
    monkeypatch.setattr(supervisor.sys, "stdin", StringIO(TOKEN + "\n"))
    captured = []

    def watch(cmd, payload, deadline, *, env=None):
        captured.append((cmd, payload, env))
        return (
            json.dumps({"ok": True, "command": "info", "data": {}, "error": None, "warnings": []}),
            "",
            0,
        )

    monkeypatch.setattr(supervisor.entry, "watch", watch)
    with pytest.raises(SystemExit) as status:
        supervisor.entrypoint()
    assert status.value.code == 0
    cmd, payload, child_env = captured[0]
    worker_request = json.loads(payload)
    assert TOKEN not in json.dumps(cmd)
    assert TOKEN not in json.dumps(worker_request["argv"])
    assert worker_request["token"] == TOKEN
    assert child_env.get("GOFILE_TOKEN") != TOKEN
    assert TOKEN not in " ".join(supervisor.sys.argv)
    assert TOKEN not in capsys.readouterr().out
