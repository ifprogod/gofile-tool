"""Verified schedule recipes: render systemd, launchd, and Windows tasks for recurring commands.

Analysis wave-C item (stage 1): generate the unit files plus install steps and keep no state —
the operator's service manager owns the schedule afterwards. Every recipe embeds a real `gft`
command line, so a recipe can never schedule a subcommand that does not exist.

`daemon` is the one long-lived recipe: it renders a supervised service (`Restart=always`,
`KeepAlive`) around `gft daemon run --config-file FILE`, because the daemon owns the per-job
intervals itself and must survive crashes rather than fire once per timer tick.
"""

from __future__ import annotations

import math
import os
import plistlib
import re
import shlex
from typing import Any

from gofile_tool.errors import GofileError

PLATFORMS = ("systemd", "launchd", "windows")

_CLOCK = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

# recipe -> (default interval seconds | default clock time, argv builder key)
_RECIPES: dict[str, dict[str, Any]] = {
    "doctor": {"every": None, "at": "03:00", "argv": ("doctor", "--local")},
    "queue-drain": {"every": 300.0, "at": None, "argv": ("queue", "drain")},
    "sync-mirror": {"every": 900.0, "at": None, "argv": ("sync", "--mirror")},
    "daemon": {"every": None, "at": None, "argv": ("daemon", "run"), "service": True},
}


def _argv(
    recipe: str,
    folder_id: str | None,
    local_dir: str | None,
    config_file: str | None,
) -> tuple[str, ...]:
    """Build the concrete command line for one recipe, validating its required arguments."""
    spec = _RECIPES[recipe]
    parts = list(spec["argv"])
    if recipe == "sync-mirror":
        if not folder_id or not local_dir:
            raise GofileError(
                "INVALID_INPUT",
                "sync-mirror requires --folder-id and --local-dir for the scheduled command",
            )
        parts += ["--folder-id", folder_id, local_dir]
    if recipe == "daemon":
        if not config_file:
            raise GofileError(
                "INVALID_INPUT",
                "daemon requires --config-file FILE; the service has to start from a real job list",
            )
        # `gft daemon run` refuses a config-less start, so the recipe always passes one. Expand
        # `~` here: a service manager does not expand it for an ExecStart argument.
        parts += ["--config-file", os.path.expanduser(config_file)]
    return ("gft", *parts)


def _resolve_schedule(spec: dict[str, Any], every: float | None, at: str | None) -> dict[str, Any]:
    """Apply the recipe default and validate the effective `--every`/`--at` choice."""
    if every is not None and at is not None:
        raise GofileError("INVALID_INPUT", "--every and --at are mutually exclusive")
    if every is None and at is None:
        # Recipe default: a clock time (doctor) or an interval (the rest).
        if spec["at"] is not None:
            at = spec["at"]
        else:
            every = float(spec["every"])
    if at is not None:
        if _CLOCK.match(at) is None:
            raise GofileError("INVALID_INPUT", "--at must be a 24h HH:MM clock time")
        return {"at": at}
    seconds = float(every) if every is not None else 0.0
    if seconds <= 0:
        raise GofileError("INVALID_INPUT", "--every must be a positive duration")
    return {"every_seconds": seconds}


def render_recipe(
    recipe: str,
    *,
    platform: str = "systemd",
    every: float | None = None,
    at: str | None = None,
    unit_name: str | None = None,
    folder_id: str | None = None,
    local_dir: str | None = None,
    config_file: str | None = None,
) -> dict[str, Any]:
    """Return the envelope `data` for one recipe: units, the exact command, and install steps."""
    if recipe not in _RECIPES:
        known = ", ".join(sorted(_RECIPES))
        raise GofileError("INVALID_INPUT", f"Unknown recipe {recipe!r}; choose one of: {known}")
    if platform not in PLATFORMS:
        known = ", ".join(PLATFORMS)
        raise GofileError("INVALID_INPUT", f"Unknown platform {platform!r}; choose one of: {known}")
    spec = _RECIPES[recipe]
    argv = _argv(recipe, folder_id, local_dir, config_file)
    command = shlex.join(argv)
    name = unit_name or f"gft-{recipe}"
    if spec.get("service"):
        if every is not None or at is not None:
            raise GofileError(
                "INVALID_INPUT",
                "the daemon recipe is one long-lived process; it takes no --every/--at "
                "(set an interval per job in the daemon config)",
            )
        schedule = {"service": True}
        units, install = _service_units(name, recipe, argv, command, platform)
        return {
            "recipe": recipe,
            "platform": platform,
            "name": name,
            "schedule": schedule,
            "command": command,
            "units": units,
            "install": install,
        }
    schedule = _resolve_schedule(spec, every, at)
    if platform == "systemd":
        units = _systemd_units(name, recipe, argv, schedule)
        install = [
            "systemctl --user daemon-reload",
            f"systemctl --user enable --now {name}.timer",
        ]
    elif platform == "launchd":
        units = [{"filename": f"{name}.plist", "content": _launchd_plist(name, argv, schedule)}]
        install = [
            f"cp {name}.plist ~/Library/LaunchAgents/",
            f"launchctl load ~/Library/LaunchAgents/{name}.plist",
        ]
    else:
        units = [{"filename": f"{name}.cmd", "content": _windows_task(name, command, schedule)}]
        install = [f"Run {name}.cmd once to register the scheduled task"]
    return {
        "recipe": recipe,
        "platform": platform,
        "name": name,
        "schedule": schedule,
        "command": command,
        "units": units,
        "install": install,
    }


def _service_units(
    name: str, recipe: str, argv: tuple[str, ...], command: str, platform: str
) -> tuple[list[dict[str, str]], list[str]]:
    """Render one always-on service unit for the long-lived daemon recipe."""
    if platform == "systemd":
        content = (
            "[Unit]\n"
            f"Description=gofile-tool schedule recipe: {recipe}\n"
            "After=network-online.target\n"
            "\n"
            "[Service]\n"
            "Type=simple\n"
            f"ExecStart={shlex.join(argv)}\n"
            "Restart=always\n"
            "RestartSec=5s\n"
            "KillSignal=SIGTERM\n"
            "\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )
        install = [
            "systemctl --user daemon-reload",
            f"systemctl --user enable --now {name}.service",
        ]
        return [{"filename": f"{name}.service", "content": content}], install
    if platform == "launchd":
        payload: dict[str, Any] = {
            "Label": f"com.gofile-tool.{name}",
            "ProgramArguments": list(argv),
            "RunAtLoad": True,
            "KeepAlive": True,
        }
        content = plistlib.dumps(payload, fmt=plistlib.FMT_XML).decode("utf-8")
        install = [
            f"cp {name}.plist ~/Library/LaunchAgents/",
            f"launchctl load -w ~/Library/LaunchAgents/{name}.plist",
        ]
        return [{"filename": f"{name}.plist", "content": content}], install
    content = (
        f'@echo off\r\nschtasks /create /tn "{name}" /tr "{command}" /sc onstart /rl highest\r\n'
    )
    install = [f"Run {name}.cmd once from an elevated prompt to register the start-up task"]
    return [{"filename": f"{name}.cmd", "content": content}], install


def _systemd_units(
    name: str, recipe: str, argv: tuple[str, ...], schedule: dict[str, Any]
) -> list[dict[str, str]]:
    description = f"gofile-tool schedule recipe: {recipe}"
    service = (
        "[Unit]\n"
        f"Description={description}\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={shlex.join(argv)}\n"
    )
    if "at" in schedule:
        hour, minute = schedule["at"].split(":")
        timing = f"OnCalendar=*-*-* {int(hour):02d}:{int(minute):02d}:00"
    else:
        timing = f"OnUnitActiveSec={int(schedule['every_seconds'])}s"
    timer = (
        "[Unit]\n"
        f"Description={description} timer\n"
        "\n"
        "[Timer]\n"
        f"{timing}\n"
        "Persistent=true\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )
    return [
        {"filename": f"{name}.service", "content": service},
        {"filename": f"{name}.timer", "content": timer},
    ]


def _launchd_plist(name: str, argv: tuple[str, ...], schedule: dict[str, Any]) -> str:
    payload: dict[str, Any] = {
        "Label": f"com.gofile-tool.{name}",
        "ProgramArguments": list(argv),
        "RunAtLoad": False,
    }
    if "at" in schedule:
        hour, minute = schedule["at"].split(":")
        payload["CalendarInterval"] = [{"Hour": int(hour), "Minute": int(minute)}]
    else:
        payload["StartInterval"] = int(schedule["every_seconds"])
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML).decode("utf-8")


def _windows_task(name: str, command: str, schedule: dict[str, Any]) -> str:
    if "at" in schedule:
        when = f"/sc daily /st {schedule['at']}"
    else:
        minutes = max(1, math.ceil(float(schedule["every_seconds"]) / 60))
        when = f"/sc minute /mo {minutes}"
    return f'@echo off\r\nschtasks /create /tn "{name}" /tr "{command}" {when}\r\n'
