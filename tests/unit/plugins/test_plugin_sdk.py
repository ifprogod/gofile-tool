"""Plugin SDK: manifest parsing, semver compatibility, registry."""

from __future__ import annotations

import types
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.plugins import sdk
from gofile_tool.plugins.sdk import (
    PLUGIN_API_VERSION,
    PluginManifest,
    PluginRegistry,
    is_compatible,
    parse_semver,
)


def test_plugin_sdk_and_registry() -> None:
    assert PLUGIN_API_VERSION
    assert parse_semver("1.2.3") == (1, 2, 3)
    with pytest.raises(GofileError):
        parse_semver("v1")
    assert is_compatible("1.0.0")
    assert not is_compatible("2.0.0")
    assert not is_compatible("1.99.0")
    manifest = PluginManifest("x", "1.0.0", "1.0.0", "storage", lambda **kwargs: kwargs)
    registry = PluginRegistry()
    registry.register(manifest)
    assert registry.create("storage", "x", key=1) == {"key": 1}
    assert registry.manifests() == [manifest]
    assert registry.manifests("other") == []
    with pytest.raises(GofileError):
        registry.register(manifest)
    registry.register(manifest, replace=True)
    with pytest.raises(GofileError):
        registry.create("storage", "missing")
    for bad in (
        PluginManifest("", "1.0.0", "1.0.0", "storage", lambda: None),
        PluginManifest("x", "v1", "1.0.0", "storage", lambda: None),
        PluginManifest("x", "1.0.0", "nope", "storage", lambda: None),
    ):
        with pytest.raises(GofileError):
            registry.register(bad)
    incompatible = PluginManifest("new", "1.0.0", "2.0.0", "storage", lambda: None)
    with pytest.raises(GofileError):
        registry.register(incompatible)
    assert registry.discover("gofile_tool.no_such_group") == 0


def test_plugin_discovery_and_default_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = sdk.PluginManifest("p", "1.0.0", "1.0.0", "storage", lambda: "ok")
    entry = types.SimpleNamespace(name="p", load=lambda: manifest)
    collection = types.SimpleNamespace(select=lambda group: [entry])
    monkeypatch.setattr(sdk.metadata, "entry_points", lambda: collection)
    registry = sdk.PluginRegistry()
    assert registry.discover() == 1
    assert registry.create("storage", "p") == "ok"
    bad_entry = types.SimpleNamespace(name="bad", load=lambda: object())
    monkeypatch.setattr(
        sdk.metadata,
        "entry_points",
        lambda: types.SimpleNamespace(select=lambda group: [bad_entry]),
    )
    with pytest.raises(GofileError):
        sdk.PluginRegistry().discover()
    legacy = {"gofile_tool.plugins": [entry]}

    class LegacyEntryPoints:
        def get(self, group: str, default: Any) -> Any:
            return legacy[group]

    monkeypatch.setattr(sdk.metadata, "entry_points", lambda: LegacyEntryPoints())
    assert sdk.PluginRegistry().discover() == 1
    assert sdk.default_registry() is sdk.default_registry()


def test_plugin_registry_registers_each_plugin_once() -> None:
    import threading

    from gofile_tool.plugins.sdk import PLUGIN_API_VERSION, PluginManifest, PluginRegistry

    registry = PluginRegistry()
    manifest = PluginManifest(
        name="demo",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        kind="storage",
        factory=lambda **kwargs: kwargs,
    )
    barrier = threading.Barrier(8)
    results: list[str] = []
    results_lock = threading.Lock()

    def register() -> None:
        barrier.wait()
        try:
            registry.register(manifest)
            outcome = "ok"
        except GofileError as error:
            outcome = error.code
        with results_lock:
            results.append(outcome)

    threads = [threading.Thread(target=register) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["COLLISION"] * 7 + ["ok"]
    assert registry.create("storage", "demo", bucket="b") == {"bucket": "b"}
    assert [item.name for item in registry.manifests("storage")] == ["demo"]


def test_requires_api_gate_and_validation() -> None:
    from gofile_tool.plugins.sdk import host_satisfies

    assert host_satisfies("1.0.0")
    assert host_satisfies("1.0.0", current="1.2.0")
    assert not host_satisfies("1.99.0", current="1.2.0")
    assert not host_satisfies("2.0.0", current="1.2.0")
    with pytest.raises(GofileError, match="semantic"):
        host_satisfies("v1")

    good = PluginManifest(
        "needs-minor",
        "1.0.0",
        "1.0.0",
        "storage",
        lambda **kwargs: kwargs,
        requires_api="1.0.0",
    )
    registry = PluginRegistry()
    registry.register(good)
    assert registry.create("storage", "needs-minor") == {}

    too_new = PluginManifest(
        "future",
        "1.0.0",
        "1.0.0",
        "storage",
        lambda **kwargs: kwargs,
        requires_api="9.0.0",
    )
    with pytest.raises(GofileError) as caught:
        registry.register(too_new)
    assert caught.value.code == "INVALID_INPUT"

    malformed = PluginManifest(
        "bad-req",
        "1.0.0",
        "1.0.0",
        "storage",
        lambda **kwargs: kwargs,
        requires_api="not-semver",
    )
    with pytest.raises(GofileError) as caught:
        malformed.validate()
    assert caught.value.code == "INVALID_INPUT"


def test_register_skip_identical_is_idempotent_but_collides_on_difference() -> None:
    manifest = PluginManifest("dup", "1.0.0", "1.0.0", "storage", lambda **kwargs: kwargs)
    registry = PluginRegistry()
    registry.register(manifest, skip_identical=True)
    registry.register(manifest, skip_identical=True)  # same manifest: no-op
    assert len(registry.manifests()) == 1
    other = PluginManifest("dup", "2.0.0", "1.0.0", "storage", lambda **kwargs: kwargs)
    with pytest.raises(GofileError) as caught:
        registry.register(other, skip_identical=True)
    assert caught.value.code == "COLLISION"


def test_distinct_factories_with_equal_metadata_collide() -> None:
    """Two entry points sharing name/kind/version but not code must not silently merge.

    Entry-point plugins are not hash-pinned: keeping whichever registered first
    would hide the second implementation entirely.
    """
    from gofile_tool.plugins.sdk import PLUGIN_API_VERSION, PluginRegistry

    registry = PluginRegistry()

    def factory_a(**kwargs):
        return "a"

    def factory_b(**kwargs):
        return "b"

    manifest_a = PluginManifest(
        name="twin",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        kind="storage",
        factory=factory_a,
    )
    manifest_b = PluginManifest(
        name="twin",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        kind="storage",
        factory=factory_b,
    )
    registry.register(manifest_a, skip_identical=True)
    with pytest.raises(GofileError) as caught:
        registry.register(manifest_b, skip_identical=True)
    assert caught.value.code == "COLLISION"
    # Same factory object re-registered stays idempotent.
    registry.register(manifest_a, skip_identical=True)
    assert registry.create("storage", "twin") == "a"
