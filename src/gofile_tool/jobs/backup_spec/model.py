"""Backup job specification: TOML loading, validation, and the job model."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError


@dataclass(frozen=True)
class BackupJob:
    """One validated backup job: source, destination folder, and options."""

    name: str
    source: Path
    folder_id: str
    compression: str = "gz"
    schedule: str | None = None
    include: str | None = None
    exclude: str | None = None
    min_size: int = 0
    max_size: int | None = None
    max_files: int = 1_000_000
    retention: int = 0
    verify: bool = True
    storage: str = "gofile"
    storage_options: Mapping[str, Any] = field(default_factory=dict)


_PROGRAMMATIC_STORAGE_OPTIONS = frozenset({"client", "session", "sftp_client"})


def _toml_loads(text: str) -> dict[str, Any]:
    try:
        import tomllib
    except ImportError:
        try:
            import tomli as tomllib  # type: ignore[import-not-found,no-redef]
        except ImportError:
            raise GofileError(
                "INVALID_INPUT", "TOML job files require Python 3.11+ or `pip install tomli`"
            ) from None
    return dict(tomllib.loads(text))


def load_job_spec(path: str | os.PathLike[str]) -> BackupJob:
    """Load and validate a `.json` or `.toml` backup job specification."""
    spec_path = Path(os.path.abspath(Path(path).expanduser()))
    if not spec_path.is_file() or spec_path.is_symlink():
        raise GofileError("INVALID_INPUT", f"Backup job spec is not a regular file: {spec_path}")
    text = spec_path.read_text(encoding="utf-8")
    if spec_path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except ValueError:
            raise GofileError("SCHEMA_ERROR", "Backup job JSON is malformed") from None
    elif spec_path.suffix.lower() == ".toml":
        data = _toml_loads(text)
    else:
        raise GofileError("INVALID_INPUT", "Backup job spec must be .json or .toml")
    if not isinstance(data, dict):
        raise GofileError("SCHEMA_ERROR", "Backup job root must be an object")
    return parse_job_spec(data, base_dir=spec_path.parent)


def _validate_job_identity(data: Mapping[str, Any]) -> None:
    """Reject unknown fields and invalid name/source/folder_id/compression."""
    unknown = set(data) - {
        "name",
        "source",
        "folder_id",
        "compression",
        "schedule",
        "include",
        "exclude",
        "min_size",
        "max_size",
        "max_files",
        "retention",
        "verify",
        "storage",
        "storage_options",
    }
    if unknown:
        raise GofileError("SCHEMA_ERROR", f"Unknown backup job fields: {sorted(unknown)}")
    name = data.get("name")
    source = data.get("source")
    folder_id = data.get("folder_id")
    if not isinstance(name, str) or not name.strip():
        raise GofileError("INVALID_INPUT", "Backup job requires a non-empty name")
    if not isinstance(source, str) or not source:
        raise GofileError("INVALID_INPUT", "Backup job requires a source directory")
    if not isinstance(folder_id, str) or not folder_id:
        raise GofileError("INVALID_INPUT", "Backup job requires folder_id")
    compression = str(data.get("compression", "gz"))
    if compression not in ("gz", "zst", "xz", "none"):
        raise GofileError("INVALID_INPUT", f"Unsupported backup compression: {compression!r}")


def _validate_job_limits(data: Mapping[str, Any]) -> None:
    """Reject out-of-range numeric limits, bad verify/storage_options, and bad schedule."""
    retention = data.get("retention", 0)
    max_files = data.get("max_files", 1_000_000)
    min_size = data.get("min_size", 0)
    max_size = data.get("max_size")
    for label, value, low, high in (
        ("retention", retention, 0, 10_000),
        ("max_files", max_files, 1, 10_000_000),
        ("min_size", min_size, 0, 1 << 60),
    ):
        if type(value) is not int or not low <= value <= high:
            raise GofileError("INVALID_INPUT", f"Backup job {label} is out of range")
    if max_size is not None and (type(max_size) is not int or not 0 <= max_size <= 1 << 60):
        raise GofileError("INVALID_INPUT", "Backup job max_size is out of range")
    if max_size is not None and max_size < min_size:
        raise GofileError("INVALID_INPUT", "Backup job max_size must be >= min_size")
    verify = data.get("verify", True)
    if not isinstance(verify, bool):
        raise GofileError("INVALID_INPUT", "Backup job verify must be boolean")
    storage_options = data.get("storage_options", {})
    if not isinstance(storage_options, dict):
        raise GofileError("INVALID_INPUT", "Backup job storage_options must be an object")
    reserved = sorted(set(storage_options) & _PROGRAMMATIC_STORAGE_OPTIONS)
    if reserved:
        # A declarative spec can only carry data; transport objects are injected
        # programmatically and would fail deep inside the plugin otherwise.
        raise GofileError("INVALID_INPUT", f"Backup job storage_options cannot set: {reserved}")
    schedule = data.get("schedule")
    if schedule is not None and (not isinstance(schedule, str) or not schedule.strip()):
        raise GofileError("INVALID_INPUT", "Backup job schedule must be a non-empty string")


def parse_job_spec(data: Mapping[str, Any], *, base_dir: Path) -> BackupJob:
    """Validate one job specification mapping and resolve paths against `base_dir`."""
    _validate_job_identity(data)
    _validate_job_limits(data)
    name = data["name"]
    source = data["source"]
    folder_id = data["folder_id"]
    compression = str(data.get("compression", "gz"))
    retention = data.get("retention", 0)
    max_files = data.get("max_files", 1_000_000)
    min_size = data.get("min_size", 0)
    max_size = data.get("max_size")
    verify = data.get("verify", True)
    schedule = data.get("schedule")
    storage = str(data.get("storage", "gofile"))
    storage_options = data.get("storage_options", {})
    source_path = (base_dir / source).resolve() if not Path(source).is_absolute() else Path(source)
    return BackupJob(
        name=name.strip(),
        source=source_path,
        folder_id=folder_id,
        compression=compression,
        schedule=schedule,
        include=_optional_str(data.get("include"), "include"),
        exclude=_optional_str(data.get("exclude"), "exclude"),
        min_size=min_size,
        max_size=max_size,
        max_files=max_files,
        retention=retention,
        verify=verify,
        storage=storage,
        storage_options=storage_options,
    )


def _optional_str(value: Any, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise GofileError("INVALID_INPUT", f"Backup job {label} must be a string")
    return value
