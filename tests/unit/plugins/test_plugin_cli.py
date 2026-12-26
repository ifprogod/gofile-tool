"""`gft plugin` subcommands: install, list, verify envelopes and exit codes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.plugins import cli as plugin_cli


@pytest.fixture(autouse=True)
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    code = plugin_cli.main(list(argv))
    payload = json.loads(capsys.readouterr().out)
    return code, payload


def test_plugin_list_reports_builtins_and_empty_allowlist(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, payload = _run(capsys, "list")
    assert code == 0 and payload["ok"] is True
    names = {item["name"] for item in payload["data"]["plugins"]}
    assert {"local", "s3", "sftp", "webdav"} <= names
    assert payload["data"]["allowlist"] == []


def test_plugin_install_then_verify_roundtrip(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    plugin = tmp_path / "demo.py"
    plugin.write_text(
        "from gofile_tool.plugins.sdk import PLUGIN_API_VERSION, PluginManifest\n"
        "PLUGIN = PluginManifest(name='demo', version='0.1.0', "
        "api_version=PLUGIN_API_VERSION, kind='storage', factory=dict)\n",
        encoding="utf-8",
    )
    code, payload = _run(capsys, "install", str(plugin))
    assert code == 0 and payload["data"]["ok"] is True
    assert len(payload["data"]["sha256"]) == 64
    code, payload = _run(capsys, "verify")
    assert code == 0 and payload["data"]["results"][0]["status"] == "ok"
    plugin.write_text(plugin.read_text(encoding="utf-8") + "# tampered\n", encoding="utf-8")
    code, payload = _run(capsys, "verify")
    assert code == 0 and payload["data"]["results"][0]["status"] == "mismatch"
    # list exposes the pin status but must not load the tampered file
    code, payload = _run(capsys, "list")
    assert payload["data"]["allowlist"][0]["status"] == "mismatch"
    assert not any(item["name"] == "demo" for item in payload["data"]["plugins"])


def test_plugin_install_missing_file_reports_not_found(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    code, payload = _run(capsys, "install", str(tmp_path / "ghost.py"))
    assert code == 3
    assert payload["ok"] is False
    assert payload["error"]["code"] == "NOT_FOUND"


def test_plugin_unknown_subcommand_is_invalid_input(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, payload = _run(capsys, "frobnicate")
    assert code == 2
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INVALID_INPUT"


def test_plugin_list_registers_builtins_when_entry_points_are_absent(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without entry points the manual builtin registration must still fill the list."""
    import gofile_tool.plugins.sdk as sdk
    from gofile_tool.plugins.sdk import PluginRegistry

    fresh = PluginRegistry()
    monkeypatch.setattr(sdk, "default_registry", lambda: fresh)

    class _EmptyEntryPoints:
        def select(self, **kwargs: Any) -> list[Any]:
            return []

    monkeypatch.setattr(sdk.metadata, "entry_points", lambda: _EmptyEntryPoints())
    code, payload = _run(capsys, "list")
    assert code == 0
    names = {item["name"] for item in payload["data"]["plugins"]}
    assert {"local", "s3", "sftp", "webdav"} <= names


def test_plugin_invalid_arguments_do_not_echo_secrets(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An unsupported option carrying a secret must not appear in the envelope."""
    secret = "SUPER-SECRET-TOKEN-42"
    code, payload = _run(capsys, "--token", secret)
    assert code == 2
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INVALID_INPUT"
    dump = json.dumps(payload)
    assert secret not in dump
    assert "--help" in payload["error"]["message"]


def test_plugin_accepts_json_flag_and_renders_lists_on_a_terminal(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`--json` is part of the global contract; a terminal gets a table instead."""
    code, payload = _run(capsys, "list", "--json")
    assert code == 0 and payload["command"] == "plugin"

    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    code = plugin_cli.main(["list"])
    out = capsys.readouterr()
    assert code == 0
    assert "NAME" in out.out and "plugin(s)" in out.out

    code = plugin_cli.main(["install", str(tmp_path / "missing.py")])
    out = capsys.readouterr()
    assert code == 3
    assert out.err.startswith("NOT_FOUND: Plugin file not found:")
    assert out.out == ""


def test_plugin_install_reports_a_missing_file_as_not_found(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    code, payload = _run(capsys, "install", str(tmp_path / "absent.py"))
    assert code == 3
    assert payload["error"]["code"] == "NOT_FOUND"
    assert "absent.py" in payload["error"]["message"]


def test_plugin_human_renderers_cover_install_and_scalar_payloads(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`verify` and `install` print key/value lines; a scalar payload still prints."""
    plugin = tmp_path / "demo.py"
    plugin.write_text("# plugin\n", encoding="utf-8")
    plugin_cli.main(["install", str(plugin), "--json"])
    capsys.readouterr()

    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    assert plugin_cli.main(["verify"]) == 0
    verified = capsys.readouterr().out
    assert "ok: True" in verified and "results:" in verified

    import io

    stream = io.StringIO()
    plugin_cli._render_human("verify", "done", stream)
    assert stream.getvalue() == "done\n"
