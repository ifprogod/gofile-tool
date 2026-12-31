"""CLI and handler coverage for the expansion commands."""

from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.cli import expansion_handlers as handlers
from gofile_tool.cli.engine import run
from gofile_tool.errors import GofileError
from gofile_tool.transfers.crypto import generate_x25519_keypair


def _args(tmp_path: Path, **overrides: Any) -> Namespace:
    values: dict[str, Any] = {
        "cmd": "x",
        "target": None,
        "out": ".",
        "once": False,
        "max_cycles": 1,
        "watch_interval": 0.01,
        "role": "viewer",
        "audit_log": None,
        "bind_host": "127.0.0.1",
        "port": 0,
        "allow_remote": False,
        "key_env": None,
        "identity_key_env": None,
        "passphrase_env": [],
        "recipient": [],
        "recipient_pubkey": None,
        "kdf": "argon2id",
    }
    values.update(overrides)
    return Namespace(**values)


def test_plugin_list_cli() -> None:
    envelope, code, _args_ns = run(["plugin-list", "--json"])
    assert code == 0 and envelope["ok"]
    names = {item["name"] for item in envelope["data"]["plugins"]}
    assert names == {"local", "s3", "sftp", "webdav"}
    assert envelope["data"]["api_version"] == "1.0.0"
    # A second call observes the already-registered builtins.
    assert handlers.run_plugin_list_command(_args(Path(".")))["ok"]


def test_controlplane_user_add_and_audit_verify_cli(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    envelope, code, _ = run(
        [
            "controlplane-user-add",
            "alice",
            "--role",
            "operator",
            "--audit-log",
            str(audit),
            "--json",
        ]
    )
    assert code == 0 and envelope["data"]["role"] == "operator"
    assert envelope["data"]["token"]
    verify, code, _ = run(["audit-verify", str(audit), "--json"])
    assert code == 0 and verify["data"]["ok"] and verify["data"]["records"] == 1


def test_local_cli_errors() -> None:
    for argv in (
        ["controlplane-user-add", "--json"],
        ["audit-verify", "--json"],
        ["envelope-encrypt", "--json"],
        ["envelope-decrypt", "--json"],
    ):
        envelope, code, _ = run(argv)
        assert code != 0 and not envelope["ok"]


def test_envelope_cli_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "plain"
    source.write_bytes(b"secret payload")
    monkeypatch.setenv("GFT_TEST_PASSPHRASE", "correct horse")
    monkeypatch.setenv("GFT_TEST_SECOND", "second passphrase")
    keypair = generate_x25519_keypair()
    encrypted = tmp_path / "secret.gft3"
    envelope, code, _ = run(
        [
            "envelope-encrypt",
            str(source),
            "-o",
            str(encrypted),
            "--passphrase-env",
            "GFT_TEST_PASSPHRASE",
            "--passphrase-env",
            "GFT_TEST_SECOND",
            "--recipient",
            keypair["public_key"],
            "--json",
        ]
    )
    assert code == 0 and envelope["data"]["recipients"] == 3
    for index, args in enumerate(
        (
            ["--key-env", "GFT_TEST_PASSPHRASE"],
            ["--identity-key-env", "GFT_TEST_IDENTITY"],
        )
    ):
        monkeypatch.setenv("GFT_TEST_IDENTITY", keypair["private_key"])
        output = tmp_path / f"out{index}"
        decrypted, code, _ = run(
            ["envelope-decrypt", str(encrypted), "-o", str(output), *args, "--json"]
        )
        assert code == 0 and output.read_bytes() == b"secret payload"


def test_envelope_cli_default_output_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "plain"
    source.write_bytes(b"data")
    monkeypatch.setenv("GFT_TEST_EMPTY", "")
    with pytest.raises(GofileError):
        handlers.run_envelope_encrypt_command(
            _args(tmp_path, cmd="envelope-encrypt", target=str(source), passphrase_env=["NOPE"])
        )
    with pytest.raises(GofileError):
        handlers.run_envelope_encrypt_command(
            _args(tmp_path, cmd="envelope-encrypt", target=str(source), key_env="GFT_TEST_EMPTY")
        )
    with pytest.raises(GofileError):
        handlers.run_envelope_encrypt_command(
            _args(tmp_path, cmd="envelope-encrypt", target=str(source))
        )
    with pytest.raises(GofileError):
        handlers.run_envelope_decrypt_command(
            _args(tmp_path, cmd="envelope-decrypt", target=str(source))
        )
    monkeypatch.setenv("GFT_TEST_PW", "pw")
    with pytest.raises(GofileError):
        handlers.run_envelope_decrypt_command(
            _args(
                tmp_path,
                cmd="envelope-decrypt",
                target=str(source),
                key_env="GFT_TEST_PW",
                identity_key_env="MISSING_IDENTITY",
            )
        )
    assert handlers._envelope_output(_args(tmp_path, target=str(source)), ".suffix") == Path(
        str(source) + ".suffix"
    )
    assert (
        handlers._envelope_output(
            _args(tmp_path, target=str(source), out=str(tmp_path / "x")), ".suffix"
        )
        == tmp_path / "x"
    )
    with pytest.raises(GofileError):
        handlers._envelope_output(_args(tmp_path), ".suffix")
    with pytest.raises(GofileError):
        handlers._job_path(_args(tmp_path))


def test_webui_cli_bind_test() -> None:
    # `--port 0` keeps the test off a fixed port: a shared or CI host that already serves `8080`
    # would otherwise turn a bind test into an `Address already in use` failure.
    envelope, code, _ = run(["webui", "--once", "--port", "0", "--json"])
    assert code == 0 and envelope["data"]["bound"]
    assert "token=" in envelope["data"]["url"]


def test_backup_handlers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "f").write_text("data")
    spec = tmp_path / "job.json"
    spec.write_text(
        json.dumps(
            {
                "name": "job",
                "source": str(source),
                "folder_id": "folder",
                "compression": "none",
                "schedule": "1h",
            }
        )
    )
    import gofile_tool.transfers.archive as archive

    monkeypatch.setattr(archive, "archive_upload", lambda client, src, **kwargs: {"ok": True})
    result = handlers.run_backup_job_command(object(), _args(tmp_path, target=str(spec)))
    assert result["ok"] and result["job"] == "job"
    scheduled = handlers.run_schedule_command(
        object(), _args(tmp_path, cmd="schedule", target=str(spec), once=False, max_cycles=1)
    )
    assert scheduled["runs"] == 1
    scheduled_once = handlers.run_schedule_command(
        object(), _args(tmp_path, cmd="schedule", target=str(spec), once=True)
    )
    assert scheduled_once["runs"] == 1
    continuous = handlers.run_schedule_command(
        object(), _args(tmp_path, cmd="schedule", target=str(spec), once=False, max_cycles=2)
    )
    assert continuous["iterations"] == 2
    no_schedule = tmp_path / "nosched.json"
    no_schedule.write_text(
        json.dumps({"name": "job", "source": str(source), "folder_id": "folder"})
    )
    with pytest.raises(GofileError):
        handlers.run_schedule_command(
            object(), _args(tmp_path, cmd="schedule", target=str(no_schedule))
        )

    def fake_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "f").write_text("data")
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", fake_download)

    class DrillClient:
        def walk(self, folder_id: str) -> list[dict[str, Any]]:
            return [{"id": "b1", "name": "job.tar", "createTime": 1}]

    drill = handlers.run_backup_drill_command(
        DrillClient(), _args(tmp_path, target=str(spec), out=str(tmp_path / "drill"))
    )
    assert drill["ok"] and drill["restore"]["archive"]["id"] == "b1"
    with pytest.raises(GofileError):
        handlers.run_backup_drill_command(object(), _args(tmp_path, target=str(spec), out="."))


def test_network_dispatch_unknown() -> None:
    assert handlers.dispatch_network(object(), _args(Path("."), cmd="unknown")) is None
    assert handlers.dispatch_local(_args(Path("."), cmd="unknown")) is None


def test_network_dispatch_and_extended_entrypoint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from gofile_tool.cli.extended_commands import execute_extended
    from gofile_tool.transfers import archive

    source = tmp_path / "source"
    source.mkdir()
    (source / "f").write_text("x")
    spec = tmp_path / "job.json"
    spec.write_text(
        json.dumps(
            {
                "name": "job",
                "source": str(source),
                "folder_id": "folder",
                "compression": "none",
                "schedule": "1h",
            }
        )
    )
    monkeypatch.setattr(archive, "archive_upload", lambda *args, **kwargs: {"ok": True})
    for command in ("backup-run", "schedule"):
        args = _args(tmp_path, cmd=command, target=str(spec), once=True, max_cycles=1)
        assert execute_extended(object(), args, None)["ok"]  # type: ignore[arg-type]
        assert handlers.dispatch_network(object(), args)["ok"]  # type: ignore[index]

    def fake_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "f").write_text("x")
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", fake_download)

    class DrillClient:
        def walk(self, folder_id: str) -> list[dict[str, Any]]:
            return [{"id": "b1", "name": "job.tar", "createTime": 1}]

    drill_args = _args(tmp_path, cmd="backup-drill", target=str(spec), out=str(tmp_path / "drill"))
    assert execute_extended(DrillClient(), drill_args, None)["ok"]  # type: ignore[arg-type]
    assert handlers.dispatch_network(DrillClient(), drill_args)["ok"]  # type: ignore[index]


def test_handler_edge_cases(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    with pytest.raises(GofileError):
        handlers.run_controlplane_user_add_command(
            _args(tmp_path, target="alice", role="root", audit_log=str(tmp_path / "a.jsonl"))
        )
    source = tmp_path / "plain"
    source.write_bytes(b"x")
    monkeypatch.setenv("GFT_TEST_PW", "pw")
    monkeypatch.setenv("GFT_TEST_EMPTY", "")
    encrypted = tmp_path / "encrypted"
    result = handlers.run_envelope_encrypt_command(
        _args(
            tmp_path,
            cmd="envelope-encrypt",
            target=str(source),
            out=str(encrypted),
            key_env="GFT_TEST_PW",
            recipient_pubkey=generate_x25519_keypair()["public_key"],
        )
    )
    assert result["ok"]
    with pytest.raises(GofileError):
        handlers.run_envelope_decrypt_command(
            _args(
                tmp_path,
                cmd="envelope-decrypt",
                target=str(encrypted),
                key_env="GFT_TEST_EMPTY",
            )
        )
    from gofile_tool.webui import WebUIServer

    monkeypatch.setattr(WebUIServer, "serve_forever", lambda self: None)
    monkeypatch.setattr(WebUIServer, "stop", lambda self: None)
    assert handlers.run_webui_command(_args(tmp_path, once=False))["serving"] is False

    def interrupt(self: WebUIServer) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(WebUIServer, "serve_forever", interrupt)
    assert handlers.run_webui_command(_args(tmp_path, once=False))["serving"] is False


def test_plugin_list_command_registers_builtins_without_entry_points(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The legacy plugin-list command must fill built-ins even with no entry points."""
    from gofile_tool.plugins import sdk
    from gofile_tool.plugins.sdk import PluginRegistry

    fresh = PluginRegistry()
    monkeypatch.setattr(sdk, "default_registry", lambda: fresh)

    class _EmptyEntryPoints:
        def select(self, **kwargs):
            return []

    monkeypatch.setattr(sdk.metadata, "entry_points", lambda: _EmptyEntryPoints())
    data = handlers.run_plugin_list_command(_args(Path(".")))
    names = {item["name"] for item in data["plugins"]}
    assert {"local", "s3", "sftp", "webdav"} <= names


def test_gft_mcp_runs_the_bundled_server(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`gft mcp` is a passthrough to the `gft-mcp` console entry point."""
    from gofile_tool.cli import profiles
    from gofile_tool.cli.mcp_cli import mcp_main

    assert mcp_main(["--version"]) == 0
    assert capsys.readouterr().out.strip().startswith("gft-mcp ")

    seen: list[list[str]] = []

    def fake_console(argv):
        seen.append(list(argv))
        return 7

    monkeypatch.setattr("gofile_tool.integrations.mcp.console.main", fake_console)
    assert mcp_main(["--read-root", "./data"]) == 7
    assert seen == [["--read-root", "./data"]]
    assert profiles.dispatch(["mcp", "--read-root", "./data"]) == 7


def test_help_mcp_renders_the_server_parser() -> None:
    """`gft help mcp` shows the MCP options instead of a second documentation copy."""
    from gofile_tool.cli.command_help import command_help_text

    text = command_help_text("mcp")
    assert "--read-root" in text
    assert "--allow-network" in text
