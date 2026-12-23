"""Daemon configuration: a `.json` or `.toml` file of explicit recurring commands."""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tomllib

from gofile_tool.cli.units import duration
from gofile_tool.errors import GofileError
from gofile_tool.jobs.scheduler import parse_interval


@dataclass(frozen=True)
class DaemonJob:
    """One validated daemon job: the exact argv, its interval, and an optional timeout."""

    name: str
    command: tuple[str, ...]
    interval_seconds: int
    timeout_seconds: float | None = None


def _document(text: str, suffix: str, spec_path: Path) -> Any:
    if suffix == ".json":
        try:
            return json.loads(text)
        except ValueError:
            raise GofileError("SCHEMA_ERROR", "Daemon config JSON is malformed") from None
    if suffix == ".toml":
        try:
            return tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            raise GofileError("SCHEMA_ERROR", "Daemon config TOML is malformed") from None
    raise GofileError("INVALID_INPUT", f"Daemon config must be .json or .toml: {spec_path}")


def _parse_identity(
    entry: Mapping[str, Any], index: int, seen: set[str]
) -> tuple[str, tuple[str, ...]]:
    """Validate the entry shape, reject unknown fields, and return name plus argv."""
    unknown = set(entry) - {"name", "command", "interval", "timeout"}
    if unknown:
        raise GofileError("SCHEMA_ERROR", f"Unknown daemon job fields: {sorted(unknown)}")
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        raise GofileError("INVALID_INPUT", "Daemon job requires a non-empty name")
    if name in seen:
        raise GofileError("COLLISION", f"Duplicate daemon job name: {name}")
    seen.add(name)
    command = entry.get("command")
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(part, str) and part for part in command)
    ):
        raise GofileError("INVALID_INPUT", f"Daemon job {name!r} requires a non-empty command list")
    return name, tuple(command)


def _parse_timing(entry: Mapping[str, Any], name: str) -> tuple[int, float | None]:
    """Return the validated interval and optional timeout for one job."""
    raw_interval = entry.get("interval")
    if raw_interval is None:
        raise GofileError("INVALID_INPUT", f"Daemon job {name!r} requires an interval")
    interval = parse_interval(raw_interval)
    timeout: float | None = None
    if entry.get("timeout") is not None:
        try:
            timeout = float(duration(str(entry["timeout"])))
        except argparse.ArgumentTypeError as exc:
            raise GofileError(
                "INVALID_INPUT", f"Daemon job {name!r} has an invalid timeout: {exc}"
            ) from None
        if timeout <= 0:
            raise GofileError("INVALID_INPUT", f"Daemon job {name!r} timeout must be positive")
    return interval, timeout


def _parse_entry(entry: Any, index: int, seen: set[str]) -> DaemonJob:
    """Turn one config entry into a validated job record."""
    if not isinstance(entry, Mapping):
        raise GofileError("SCHEMA_ERROR", f"Daemon job at index {index} must be an object")
    name, command = _parse_identity(entry, index, seen)
    interval, timeout = _parse_timing(entry, name)
    return DaemonJob(name=name, command=command, interval_seconds=interval, timeout_seconds=timeout)


def load_daemon_config(path: str | os.PathLike[str]) -> list[DaemonJob]:
    """Load and validate a `.json` or `.toml` daemon configuration into job records."""
    spec_path = Path(os.path.abspath(Path(path).expanduser()))
    if not spec_path.is_file() or spec_path.is_symlink():
        raise GofileError("INVALID_INPUT", f"Daemon config is not a regular file: {spec_path}")
    data = _document(spec_path.read_text(encoding="utf-8"), spec_path.suffix.lower(), spec_path)
    if not isinstance(data, dict):
        raise GofileError("SCHEMA_ERROR", "Daemon config root must be an object")
    unknown = set(data) - {"version", "jobs"}
    if unknown:
        raise GofileError("SCHEMA_ERROR", f"Unknown daemon config fields: {sorted(unknown)}")
    version = data.get("version", 1)
    if version != 1:
        raise GofileError("SCHEMA_ERROR", f"Unsupported daemon config version: {version!r}")
    entries = data.get("jobs")
    if not isinstance(entries, list) or not entries:
        raise GofileError("SCHEMA_ERROR", "Daemon config requires a non-empty jobs list")
    seen: set[str] = set()
    return [_parse_entry(entry, index, seen) for index, entry in enumerate(entries)]
