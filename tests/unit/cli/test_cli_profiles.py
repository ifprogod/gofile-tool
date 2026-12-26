"""Profiles stay declarative, bounded and subordinate to explicit CLI consent."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from gofile_tool.cli import engine, profiles
from gofile_tool.cli.units import byte_rate, byte_size, duration
from gofile_tool.errors import GofileError


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "profiles.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "profiles": {
                    "weekly": {
                        "command": "check",
                        "target": "links.txt",
                        "options": {
                            "max-bytes": "10GiB",
                            "jobs": 2,
                            "workers": 4,
                            "reverse": False,
                        },
                    },
                    "fast": {
                        "command": "dl",
                        "options": {"workers": 8, "limit-rate": "5MiB/s", "auth-mode": "api"},
                    },
                },
            }
        )
    )
    return path


def test_units_are_exact_and_compatible():
    assert byte_size("1.5GiB") == 1610612736
    assert byte_size("1GB") == 1000000000
    assert byte_size("9007199254740993B") == 9007199254740993
    assert byte_size(" 1e3 KB ") == 1000000
    assert byte_rate("5MiB/s") == 5242880
    assert duration(".001") == 0.001
    assert duration("2h") == 7200
    assert duration("1d") == 86400
    for text in ("-1", "NaN", "inf", "1e1234", "1" * 129, "fish", "1XB", "0.1B"):
        with pytest.raises(argparse.ArgumentTypeError):
            byte_size(text)


def test_profiles_merge_cli_target_alias_and_mutex_override(config):
    base = ["--config", str(config)]
    args = profiles.expand(
        ["ck", "-p", "weekly", *base, "--unlimited", "-j4", "-w", "2", "-x", "alternate.txt"]
    )
    assert args == ["check"] + [
        "--unlimited",
        "-j4",
        "-w",
        "2",
        "-x",
        "alternate.txt",
    ]
    assert "--max-bytes=10GiB" in profiles.expand(["-pweekly", *base])
    assert (
        profiles.expand(["download", "CODE", "-p", "fast", *base, "--rate=1MiB/s"])[0] == "download"
    )
    merged = profiles.expand(["dl", "CODE", "-p", "fast", *base, "--rate=1MiB/s"])
    assert "--limit-rate=5MiB/s" not in merged
    assert "--workers=8" in merged
    assert profiles.expand(["profile", "init", *base]) == ["profile", "init", *base]
    assert profiles.expand(["doctor", "--local"]) == ["doctor", "--local"]
    assert profiles.profile_arguments({"command": "ck", "options": {"unlimited": True}})[0] == "ck"


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        {},
        {"command": "check", "options": {}, "extra": 1},
        {"command": 1, "options": {}},
        {"command": "check", "options": [], "target": "x"},
        {"command": "check", "options": {}, "target": 1},
        {"command": "check", "options": {}, "target": ""},
        {"command": "check", "options": {}, "target": "--execute"},
        {"command": "unknown", "options": {}},
        {"command": "check", "options": {"execute": True}},
        {"command": "delete", "options": {"yes": True}},
        {"command": "check", "options": {"token": "SECRET"}},
        {"command": "check", "options": {"unknown": True}},
        {"command": "check", "options": {"NOT_VALID": True}},
        {"command": "check", "options": {"jobs": None}},
        {"command": "check", "options": {"jobs": []}},
        {"command": "check", "options": {"jobs": {}}},
        {"command": "check", "options": {"jobs": True}},
        {"command": "check", "options": {"jobs": "oops"}},
        {"command": "check", "options": {"unlimited": "true"}},
        {"command": "check", "options": {"auth-mode": "INVALID"}},
        {"command": "download", "options": {"proxy": "http://user:SECRET@host"}},
    ],
)
def test_invalid_profile_never_echoes_values(value):
    with pytest.raises(GofileError) as error:
        profiles.profile_arguments(value)
    assert error.value.code == "INVALID_INPUT"
    assert "SECRET" not in str(error.value)


@pytest.mark.parametrize(
    "content",
    [
        "{",
        "\ud800",
        "[]",
        '{"version":2,"profiles":{}}',
        '{"version":1,"profiles":[]}',
        '{"version":1,"profiles":{"bad/name":{}}}',
        '{"version":1,"profiles":{},"extra":1}',
    ],
)
def test_invalid_config_shape(config, content):
    config.write_bytes(content.encode("utf-8", errors="surrogatepass"))
    with pytest.raises(GofileError):
        profiles.load(config)


def test_config_bounds_regular_file_no_symlinks(config, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(config)
    with pytest.raises(GofileError):
        profiles.load(link)
    with pytest.raises(GofileError):
        profiles.load(tmp_path)
    config.write_bytes(b" " * (profiles.MAX_CONFIG + 1))
    with pytest.raises(GofileError):
        profiles.load(config)


@pytest.mark.parametrize(
    "argv", [["--config", "FILE"], ["-p"], ["-p", "absent"], ["upload", "-p", "weekly"]]
)
def test_invalid_profile_selection(config, argv):
    argv = [str(config) if a == "FILE" else a for a in argv]
    if "--config" not in argv:
        argv += ["--config", str(config)]
    with pytest.raises(GofileError):
        profiles.expand(argv)


def test_init_list_show_validate_create_only(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    path = profiles.default_path()
    assert profiles.profile_main(["init"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    assert profiles.profile_main(["list"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["profiles"] == ["fast", "weekly"]
    assert profiles.profile_main(["show", "weekly"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["command"] == "check"
    assert profiles.profile_main(["validate"]) == 0
    capsys.readouterr()
    assert profiles.profile_main(["show", "missing"]) == 3
    missing = json.loads(capsys.readouterr().out)
    assert missing["error"]["code"] == "NOT_FOUND"
    assert "Unknown profile 'missing'" in missing["error"]["message"]
    assert "available: fast, weekly" in missing["error"]["message"]
    assert profiles.profile_main(["init"]) == 2
    collision = json.loads(capsys.readouterr().out)
    assert collision["error"]["code"] == "COLLISION"
    assert "already exists" in collision["error"]["message"]


@pytest.mark.parametrize(
    ("configured", "exit_code", "code", "message"),
    [
        (True, 3, "NOT_FOUND", "Unknown profile 'missing'; available: fast, weekly"),
        (False, 2, "INVALID_INPUT", "Profile config not found"),
    ],
)
def test_resolve_unknown_profile_is_read_only(config, capsys, configured, exit_code, code, message):
    path = config if configured else config.with_name("absent.json")
    before = config.read_bytes()

    assert (
        profiles.profile_main(["resolve", "missing", "--config", str(path), "--json"]) == exit_code
    )
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is False
    assert result["error"]["code"] == code
    assert message in result["error"]["message"]
    assert config.read_bytes() == before
    assert list(config.parent.iterdir()) == [config]


def test_profile_not_a_directory_is_reported_as_filesystem_error(tmp_path, capsys):
    from gofile_tool.cli.profiles import profile_main

    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x")
    result = profile_main(["list", "--config", str(blocker / "profiles.json")])
    assert result == 6
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["error"]["code"] == "FILESYSTEM_ERROR"
    assert "not a directory" in envelope["error"]["message"].lower()


def test_frontend_engine_and_entrypoint_dispatch(config, tmp_path, capsys):
    links = tmp_path / "links.txt"
    links.write_text("valid\n")
    assert engine.main(["ck", str(links), "--budget", "1GiB", "-j", "2"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["max_bytes"] == 1073741824
    assert engine.main(["profile", "validate", "--config", str(config)]) == 0
    capsys.readouterr()
    assert engine.main(["ck", "-p", "absent", "--config", str(config)]) == 3
    absent = json.loads(capsys.readouterr().out)
    assert absent["error"]["code"] == "NOT_FOUND"
    assert "Unknown profile 'absent'" in absent["error"]["message"]
    # A config path under a regular file is ENOTDIR: filesystem error (rc 6),
    # matching test_profile_not_a_directory_is_reported_as_filesystem_error.
    assert engine.main(["ck", "-p", "weekly", "--config", str(config / "missing")]) == 6
    broken = json.loads(capsys.readouterr().out)
    assert broken["error"]["code"] == "FILESYSTEM_ERROR"
    for command in (
        ["ck", str(links)],
        ["ck", str(links), "-p", "weekly", "--config", str(config)],
    ):
        run = subprocess.run(
            [sys.executable, "-m", "gofile_tool", *command],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert run.returncode == 0, run.stdout + run.stderr
        assert json.loads(run.stdout)["data"]["preview"]
    assert profiles.dispatch(["doctor", "--local"]) is None
    with pytest.raises(SystemExit) as stopped:
        profiles.dispatch(["help", "check"])
    assert stopped.value.code == 0
    capsys.readouterr()


def test_unknown_cli_flags_remain_for_real_parser_and_bad_ranges_rejected(config):
    assert "--typo" in profiles.expand(["ck", "-p", "weekly", "--config", str(config), "--typo"])
    with pytest.raises(GofileError):
        profiles.profile_arguments({"command": "check", "options": {"jobs": 0}})
    with pytest.raises(GofileError):
        profiles.profile_arguments(
            {"command": "check", "options": {"max-bytes": "1GiB", "unlimited": True}}
        )


@pytest.mark.parametrize("deadline", [0, float("inf")])
def test_nonpositive_deadline_defense_in_supervisor(monkeypatch, capsys, deadline):
    from argparse import Namespace
    from types import SimpleNamespace

    from gofile_tool.cli import supervisor

    monkeypatch.setattr(sys, "argv", ["gft", "doctor"])
    monkeypatch.setattr(
        supervisor.entry,
        "build_parser",
        lambda: SimpleNamespace(
            parse_args=lambda argv: Namespace(
                deadline=deadline, no_color=True, format="json", json=True
            )
        ),
    )
    with pytest.raises(SystemExit) as ended:
        supervisor.entrypoint()
    assert ended.value.code == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "INVALID_INPUT"


def test_focused_frontend_help():
    from gofile_tool.cli.command_help import command_help_text

    assert "gft check" in command_help_text("ck")
    assert "gft profile" in command_help_text("profiles")


def test_default_path_honors_xdg_config_home(monkeypatch):
    """F110: XDG_CONFIG_HOME (absolute) wins; relative values are ignored per XDG spec."""
    from gofile_tool.cli.profiles import model

    monkeypatch.setenv("XDG_CONFIG_HOME", "/tmp/xdg-qa-profiles")
    assert model.default_path() == Path("/tmp/xdg-qa-profiles/gofile-tool/profiles.json")
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative/xdg")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("/home/fake")))
    assert model.default_path() == Path("/home/fake/.config/gofile-tool/profiles.json")
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert model.default_path() == Path("/home/fake/.config/gofile-tool/profiles.json")


def test_first_run_missing_config_lists_empty_with_init_hint(tmp_path, capsys):
    """A fresh machine with no profiles.json lists empty instead of erroring."""
    from gofile_tool.cli.profiles import profile_main

    missing = str(tmp_path / "fresh" / "profiles.json")
    assert profile_main(["list", "--config", missing]) == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is True
    assert envelope["data"]["profiles"] == []
    assert any("profile init" in warning for warning in envelope["warnings"])
    assert profile_main(["validate", "--config", missing]) == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is True
    assert envelope["data"]["profiles"] == []
    # show/resolve still need a config file and say so actionably.
    assert profile_main(["show", "weekly", "--config", missing]) == 2
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "Profile config not found" in envelope["error"]["message"]
    assert "profile init" in envelope["error"]["message"]


def test_expand_names_the_missing_profile_flag(config):
    from gofile_tool.cli.profiles import expand

    with pytest.raises(GofileError) as error:
        expand(["ck", "--config", str(config)])
    assert "-p/--profile" in str(error.value)
    with pytest.raises(GofileError) as error:
        expand(["ck", "-p", "", "--config", str(config)])
    assert "-p/--profile: profile NAME required" in str(error.value)


def test_expand_missing_config_is_actionable(tmp_path):
    from gofile_tool.cli.profiles import expand

    missing = str(tmp_path / "fresh" / "profiles.json")
    with pytest.raises(GofileError) as error:
        expand(["ck", "-p", "weekly", "--config", missing])
    assert error.value.code == "INVALID_INPUT"
    assert "Profile config not found" in str(error.value)
    assert "profile init" in str(error.value)


def test_show_without_name_lists_available(tmp_path, capsys):
    from gofile_tool.cli.profiles import profile_main

    config = tmp_path / "profiles.json"
    config.write_text(json.dumps({"version": 1, "profiles": {}}))
    assert profile_main(["show", "--config", str(config)]) == 2
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "Profile name required" in envelope["error"]["message"]
    assert "(none)" in envelope["error"]["message"]


def test_global_json_before_a_frontend_command_reaches_its_parser(tmp_path, capsys):
    """`gft --json queue list` routes to the queue parser with the flag moved after it."""
    rc = profiles.dispatch(["--json", "queue", "list", "--queue-dir", str(tmp_path / "q")])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "queue"
    assert payload["data"]["action"] == "list"
    assert payload["data"]["result"] == []

    assert profiles.dispatch(["--json", "doctor", "--local"]) is None
