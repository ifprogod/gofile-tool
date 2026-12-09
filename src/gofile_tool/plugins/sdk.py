"""Semver-gated plugin SDK for storage backends and future extension points."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from importlib import metadata
from typing import Any, Callable, Iterable, Optional

from gofile_tool.errors import GofileError

PLUGIN_API_VERSION = "1.0.0"
_SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


@dataclass(frozen=True)
class PluginManifest:
    """Metadata and factory of one registered plugin."""

    name: str
    version: str
    api_version: str
    kind: str
    factory: Callable[..., Any]

    def validate(self) -> None:
        """Raise `INVALID_INPUT` unless the name, kind, and versions are valid."""
        if not self.name or not self.kind:
            raise GofileError("INVALID_INPUT", "Plugin manifest requires name and kind")
        if not _SEMVER.match(self.version) or not _SEMVER.match(self.api_version):
            raise GofileError("INVALID_INPUT", "Plugin versions must be semantic MAJOR.MINOR.PATCH")


def parse_semver(value: str) -> tuple[int, int, int]:
    """Return the `(major, minor, patch)` integers of a semantic version."""
    match = _SEMVER.match(value)
    if not match:
        raise GofileError("INVALID_INPUT", f"Invalid semantic version: {value!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def is_compatible(api_version: str, current: str = PLUGIN_API_VERSION) -> bool:
    """Compatible when the major matches and the plugin's minor is not newer."""
    major, minor, _patch = parse_semver(api_version)
    cur_major, cur_minor, _cur_patch = parse_semver(current)
    return major == cur_major and minor <= cur_minor


class PluginRegistry:
    """Validated registry of plugin factories, optionally loaded from entry points."""

    def __init__(self) -> None:
        self._plugins: dict[tuple[str, str], PluginManifest] = {}
        self._lock = threading.RLock()

    def register(self, manifest: PluginManifest, *, replace: bool = False) -> None:
        """Validate and register a manifest; duplicates need `replace=True`."""
        manifest.validate()
        if not is_compatible(manifest.api_version):
            raise GofileError(
                "INVALID_INPUT",
                f"Plugin {manifest.name!r} targets incompatible API {manifest.api_version}; "
                f"host API is {PLUGIN_API_VERSION}",
            )
        key = (manifest.kind, manifest.name)
        # The collision check and the insert are one atomic step: two threads
        # registering the same plugin must not both succeed.
        with self._lock:
            if key in self._plugins and not replace:
                raise GofileError(
                    "COLLISION", f"Plugin already registered: {manifest.kind}/{manifest.name}"
                )
            self._plugins[key] = manifest

    def create(self, kind: str, name: str, **kwargs: Any) -> Any:
        """Instantiate the registered plugin for `kind` and `name`."""
        with self._lock:
            manifest = self._plugins.get((kind, name))
        if manifest is None:
            raise GofileError("NOT_FOUND", f"No {kind} plugin registered as {name!r}")
        return manifest.factory(**kwargs)

    def manifests(self, kind: Optional[str] = None) -> list[PluginManifest]:
        """Return the registered manifests, optionally filtered by `kind`, sorted."""
        with self._lock:
            values = list(self._plugins.values())
        if kind is not None:
            values = [item for item in values if item.kind == kind]
        return sorted(values, key=lambda item: (item.kind, item.name))

    def discover(self, group: str = "gofile_tool.plugins") -> int:
        """Load entry-point manifests; invalid third-party plugins fail closed."""
        loaded = 0
        entry_points = metadata.entry_points()
        selected: Iterable[Any]
        if hasattr(entry_points, "select"):
            selected = entry_points.select(group=group)
        else:  # pragma: no cover - Python 3.9 compatibility shape
            selected = entry_points.get(group, [])  # type: ignore[attr-defined]
        for entry in selected:
            manifest = entry.load()
            if not isinstance(manifest, PluginManifest):
                raise GofileError(
                    "SCHEMA_ERROR", f"Plugin entry point {entry.name!r} is not a PluginManifest"
                )
            self.register(manifest)
            loaded += 1
        return loaded


_DEFAULT_REGISTRY = PluginRegistry()


def default_registry() -> PluginRegistry:
    """Return the process-wide plugin registry."""
    return _DEFAULT_REGISTRY
