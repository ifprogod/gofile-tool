"""Semver-gated plugin SDK for storage backends and future extension points."""

from __future__ import annotations

import re
import sys
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import metadata
from typing import Any, Callable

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
    # Minimum host API the plugin needs; None accepts the host as-is.
    requires_api: str | None = None

    def validate(self) -> None:
        """Raise `INVALID_INPUT` unless the name, kind, and versions are valid."""
        if not self.name or not self.kind:
            raise GofileError("INVALID_INPUT", "Plugin manifest requires name and kind")
        if not _SEMVER.match(self.version) or not _SEMVER.match(self.api_version):
            raise GofileError("INVALID_INPUT", "Plugin versions must be semantic MAJOR.MINOR.PATCH")
        if self.requires_api is not None and not _SEMVER.match(self.requires_api):
            raise GofileError("INVALID_INPUT", "requires_api must be semantic MAJOR.MINOR.PATCH")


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


def _factory_origin(factory: Any) -> tuple[str, str]:
    """Return a stable origin key for `factory`: (source file, qualified name).

    Reloading the same pinned file or rediscovering the same entry point yields
    the same origin, while two distinct implementations sharing plugin metadata
    do not.
    """
    module_name = getattr(factory, "__module__", "") or ""
    module = sys.modules.get(module_name)
    source = getattr(module, "__file__", None) if module is not None else None
    return (str(source or module_name), str(getattr(factory, "__qualname__", "")))


def _same_identity(left: PluginManifest, right: PluginManifest) -> bool:
    """Whether two manifests describe the same plugin: metadata *and* factory origin.

    Metadata alone is not enough: two entry points may publish identical
    name/kind/version while providing different factories. Ignoring the origin
    would let ``skip_identical`` keep whichever registered first and silently
    drop the other implementation, so distinct origins are a collision.
    """
    return (left.name, left.kind, left.version, left.api_version, left.requires_api) == (
        right.name,
        right.kind,
        right.version,
        right.api_version,
        right.requires_api,
    ) and _factory_origin(left.factory) == _factory_origin(right.factory)


def host_satisfies(required: str, current: str = PLUGIN_API_VERSION) -> bool:
    """Whether host API `current` meets the plugin's `required` minimum (same major, >= minor/patch)."""
    req_major, req_minor, req_patch = parse_semver(required)
    cur_major, cur_minor, cur_patch = parse_semver(current)
    return cur_major == req_major and (cur_minor, cur_patch) >= (req_minor, req_patch)


class PluginRegistry:
    """Validated registry of plugin factories, optionally loaded from entry points."""

    def __init__(self) -> None:
        self._plugins: dict[tuple[str, str], PluginManifest] = {}
        self._lock = threading.RLock()

    def register(
        self,
        manifest: PluginManifest,
        *,
        replace: bool = False,
        skip_identical: bool = False,
    ) -> None:
        """Validate and register a manifest; duplicates need `replace=True`.

        `skip_identical=True` makes re-registration of the exact same manifest a
        no-op (idempotent discovery), while a DIFFERENT manifest under the same
        key still raises `COLLISION`.
        """
        manifest.validate()
        if not is_compatible(manifest.api_version):
            raise GofileError(
                "INVALID_INPUT",
                f"Plugin {manifest.name!r} targets incompatible API {manifest.api_version}; "
                f"host API is {PLUGIN_API_VERSION}",
            )
        if manifest.requires_api is not None and not host_satisfies(manifest.requires_api):
            raise GofileError(
                "INVALID_INPUT",
                f"Plugin {manifest.name!r} requires host API {manifest.requires_api} or newer; "
                f"host API is {PLUGIN_API_VERSION}",
            )
        key = (manifest.kind, manifest.name)
        # The collision check and the insert are one atomic step: two threads
        # registering the same plugin must not both succeed.
        with self._lock:
            existing = self._plugins.get(key)
            if existing is not None and not replace:
                # Identity is metadata + factory origin: reloading a pinned file
                # re-executes it but keeps the same source path, while two
                # distinct implementations with equal metadata stay a collision.
                if skip_identical and _same_identity(existing, manifest):
                    return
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

    def manifests(self, kind: str | None = None) -> list[PluginManifest]:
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
            self.register(manifest, skip_identical=True)
            loaded += 1
        return loaded


_DEFAULT_REGISTRY = PluginRegistry()


def default_registry() -> PluginRegistry:
    """Return the process-wide plugin registry."""
    return _DEFAULT_REGISTRY
