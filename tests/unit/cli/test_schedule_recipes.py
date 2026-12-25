"""Schedule recipe rendering: three recipes, three platforms, validated inputs, no state."""

from __future__ import annotations

import plistlib

import pytest

from gofile_tool.cli.engine import run
from gofile_tool.cli.schedule_recipes import render_recipe
from gofile_tool.errors import GofileError


def _run(*argv: str):
    envelope, code, _ = run(list(argv))
    return envelope, code


# --------------------------------------------------------------------------- recipes x platforms


def test_doctor_systemd_default_is_daily_at_0300() -> None:
    data = render_recipe("doctor")
    assert data["platform"] == "systemd"
    assert data["schedule"] == {"at": "03:00"}
    assert data["command"] == "gft doctor --local"
    service, timer = data["units"]
    assert service["filename"] == "gft-doctor.service"
    assert "ExecStart=gft doctor --local" in service["content"]
    assert "Type=oneshot" in service["content"]
    assert timer["filename"] == "gft-doctor.timer"
    assert "OnCalendar=*-*-* 03:00:00" in timer["content"]
    assert "WantedBy=timers.target" in timer["content"]
    assert any("enable --now gft-doctor.timer" in step for step in data["install"])


def test_queue_drain_default_is_five_minutes() -> None:
    data = render_recipe("queue-drain")
    assert data["schedule"] == {"every_seconds": 300.0}
    assert data["command"] == "gft queue drain"
    timer = data["units"][1]["content"]
    assert "OnUnitActiveSec=300s" in timer


def test_sync_mirror_embeds_folder_and_local_dir() -> None:
    data = render_recipe("sync-mirror", folder_id="FID123", local_dir="/srv/mirror")
    assert data["command"] == "gft sync --mirror --folder-id FID123 /srv/mirror"
    assert "ExecStart=" in data["units"][0]["content"]


def test_launchd_plist_is_valid_xml_with_interval() -> None:
    data = render_recipe("queue-drain", platform="launchd", every=600)
    unit = data["units"][0]
    assert unit["filename"] == "gft-queue-drain.plist"
    payload = plistlib.loads(unit["content"].encode("utf-8"))
    assert payload["Label"] == "com.gofile-tool.gft-queue-drain"
    assert payload["ProgramArguments"] == ["gft", "queue", "drain"]
    assert payload["StartInterval"] == 600
    assert any("launchctl load" in step for step in data["install"])


def test_launchd_at_renders_calendar_interval() -> None:
    data = render_recipe("doctor", platform="launchd", at="04:30")
    payload = plistlib.loads(data["units"][0]["content"].encode("utf-8"))
    assert payload["CalendarInterval"] == [{"Hour": 4, "Minute": 30}]


def test_windows_task_schtasks_interval_rounds_to_minutes() -> None:
    data = render_recipe("queue-drain", platform="windows", every=90)
    content = data["units"][0]["content"]
    assert data["units"][0]["filename"] == "gft-queue-drain.cmd"
    assert "/sc minute /mo 2" in content
    assert '/tn "gft-queue-drain"' in content
    assert any("Run gft-queue-drain.cmd" in step for step in data["install"])


def test_windows_task_daily_clock() -> None:
    data = render_recipe("doctor", platform="windows")
    content = data["units"][0]["content"]
    assert "/sc daily /st 03:00" in content


def test_unit_name_override() -> None:
    data = render_recipe("doctor", unit_name="nightly-doctor")
    assert data["name"] == "nightly-doctor"
    assert data["units"][1]["filename"] == "nightly-doctor.timer"


# --------------------------------------------------------------------------- validation


def test_unknown_recipe_and_platform_are_invalid_input() -> None:
    with pytest.raises(GofileError, match="Unknown recipe"):
        render_recipe("nope")
    with pytest.raises(GofileError, match="Unknown platform"):
        render_recipe("doctor", platform="cron")


def test_sync_mirror_requires_arguments() -> None:
    with pytest.raises(GofileError, match="folder-id"):
        render_recipe("sync-mirror")
    with pytest.raises(GofileError, match="folder-id"):
        render_recipe("sync-mirror", folder_id="FID")


def test_every_and_at_are_mutually_exclusive() -> None:
    with pytest.raises(GofileError, match="mutually exclusive"):
        render_recipe("queue-drain", every=60, at="03:00")


def test_bad_clock_and_non_positive_interval_rejected() -> None:
    with pytest.raises(GofileError, match="HH:MM"):
        render_recipe("doctor", at="25:99")
    with pytest.raises(GofileError, match="positive"):
        render_recipe("queue-drain", every=0)


# --------------------------------------------------------------------------- CLI surface


def test_cli_schedule_recipe_doctor_envelope() -> None:
    envelope, code = _run("schedule-recipe", "doctor", "--json")
    assert code == 0 and envelope["ok"]
    data = envelope["data"]
    assert data["recipe"] == "doctor" and data["platform"] == "systemd"
    assert [u["filename"] for u in data["units"]] == [
        "gft-doctor.service",
        "gft-doctor.timer",
    ]
    assert data["install"]


def test_cli_schedule_recipe_sync_mirror_end_to_end() -> None:
    envelope, code = _run(
        "schedule-recipe",
        "sync-mirror",
        "--folder-id",
        "FID9",
        "--local-dir",
        "./mirror",
        "--platform",
        "launchd",
        "--every",
        "15m",
        "--json",
    )
    assert code == 0 and envelope["ok"]
    data = envelope["data"]
    assert data["schedule"] == {"every_seconds": 900.0}
    assert data["units"][0]["filename"] == "gft-sync-mirror.plist"


def test_cli_schedule_recipe_rejects_unknown_recipe() -> None:
    envelope, code = _run("schedule-recipe", "bogus", "--json")
    assert code != 0 and not envelope["ok"]
    assert envelope["error"]["code"] == "INVALID_INPUT"


def test_cli_schedule_recipe_options_pass_policy() -> None:
    # Every documented option must be accepted by the parser for this command.
    envelope, code = _run(
        "schedule-recipe", "doctor", "--platform", "windows", "--unit-name", "n1", "--json"
    )
    assert code == 0 and envelope["ok"]
    assert envelope["data"]["name"] == "n1"


# --------------------------------------------------------------------------- daemon service recipe


def test_daemon_systemd_recipe_is_one_restarting_service() -> None:
    data = render_recipe("daemon", config_file="./daemon.json")
    assert data["schedule"] == {"service": True}
    assert data["command"] == "gft daemon run --config-file ./daemon.json"
    (unit,) = data["units"]
    assert unit["filename"] == "gft-daemon.service"
    assert "Type=simple" in unit["content"]
    assert "Restart=always" in unit["content"]
    assert "KillSignal=SIGTERM" in unit["content"]
    assert "ExecStart=gft daemon run --config-file ./daemon.json" in unit["content"]
    assert any("enable --now gft-daemon.service" in step for step in data["install"])


def test_daemon_launchd_recipe_keeps_the_process_alive() -> None:
    data = render_recipe("daemon", platform="launchd", config_file="/etc/gft/daemon.toml")
    payload = plistlib.loads(data["units"][0]["content"].encode("utf-8"))
    assert payload["Label"] == "com.gofile-tool.gft-daemon"
    assert payload["ProgramArguments"] == [
        "gft",
        "daemon",
        "run",
        "--config-file",
        "/etc/gft/daemon.toml",
    ]
    assert payload["KeepAlive"] is True
    assert payload["RunAtLoad"] is True
    assert any("launchctl load -w" in step for step in data["install"])


def test_daemon_windows_recipe_registers_a_start_up_task() -> None:
    data = render_recipe("daemon", platform="windows", config_file="C:/gft/daemon.json")
    content = data["units"][0]["content"]
    assert data["units"][0]["filename"] == "gft-daemon.cmd"
    assert "/sc onstart" in content
    assert "--config-file C:/gft/daemon.json" in content
    assert any("elevated prompt" in step for step in data["install"])


def test_daemon_recipe_expands_home_and_requires_a_config_file() -> None:
    data = render_recipe("daemon", unit_name="mirror-daemon", config_file="~/daemon.json")
    assert data["name"] == "mirror-daemon"
    assert data["units"][0]["filename"] == "mirror-daemon.service"
    assert "~/daemon.json" not in data["command"]
    with pytest.raises(GofileError, match="--config-file"):
        render_recipe("daemon")


def test_daemon_recipe_rejects_a_schedule() -> None:
    with pytest.raises(GofileError, match="long-lived process"):
        render_recipe("daemon", config_file="./daemon.json", every=60)
    with pytest.raises(GofileError, match="long-lived process"):
        render_recipe("daemon", config_file="./daemon.json", at="03:00")


def test_cli_schedule_recipe_daemon_accepts_config_file() -> None:
    envelope, code = _run(
        "schedule-recipe",
        "daemon",
        "--config-file",
        "./daemon.json",
        "--platform",
        "launchd",
        "--json",
    )
    assert code == 0 and envelope["ok"]
    data = envelope["data"]
    assert data["recipe"] == "daemon"
    assert data["units"][0]["filename"] == "gft-daemon.plist"
    assert "--config-file ./daemon.json" in data["command"]
