"""Hash-pinned plugin allowlist: install, verify, and guarded loading."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.plugins import store
from gofile_tool.plugins.sdk import PLUGIN_API_VERSION, PluginManifest, PluginRegistry


@pytest.fixture(autouse=True)
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))


def _write_plugin(path: Path, name: str = "demo") -> Path:
    path.write_text(
        "from gofile_tool.plugins.sdk import PLUGIN_API_VERSION, PluginManifest\n"
        "def _factory(**kwargs):\n"
        "    return kwargs\n"
        f"PLUGIN = PluginManifest(name={name!r}, version='0.1.0', "
        f"api_version=PLUGIN_API_VERSION, kind='storage', factory=_factory)\n",
        encoding="utf-8",
    )
    return path


def test_install_pins_sha256_and_verify_detects_tampering(tmp_path: Path) -> None:
    plugin = _write_plugin(tmp_path / "demo.py")
    entry = store.install_plugin(str(plugin))
    assert entry["sha256"] == store.sha256_file(plugin)
    assert entry["path"] == str(plugin.resolve())
    assert [row["status"] for row in store.verify_allowlist()] == ["ok"]
    plugin.write_text(plugin.read_text(encoding="utf-8") + "# tampered\n", encoding="utf-8")
    assert [row["status"] for row in store.verify_allowlist()] == ["mismatch"]


def test_install_missing_file_is_invalid_input(tmp_path: Path) -> None:
    with pytest.raises(GofileError) as caught:
        store.install_plugin(str(tmp_path / "ghost.py"))
    assert caught.value.code == "INVALID_INPUT"


def test_reinstall_replaces_the_pin_for_the_same_path(tmp_path: Path) -> None:
    plugin = _write_plugin(tmp_path / "demo.py")
    store.install_plugin(str(plugin))
    plugin.write_text(plugin.read_text(encoding="utf-8") + "# v2\n", encoding="utf-8")
    store.install_plugin(str(plugin))
    entries = store.load_allowlist()
    assert len(entries) == 1
    assert entries[0]["sha256"] == store.sha256_file(plugin)
    assert [row["status"] for row in store.verify_allowlist()] == ["ok"]


def test_corrupt_allowlist_fails_closed(tmp_path: Path) -> None:
    path = store.allowlist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(GofileError) as caught:
        store.load_allowlist()
    assert caught.value.code == "SCHEMA_ERROR"
    path.write_text(json.dumps({"version": 99, "plugins": []}), encoding="utf-8")
    with pytest.raises(GofileError) as caught:
        store.load_allowlist()
    assert caught.value.code == "SCHEMA_ERROR"
    path.write_text(
        json.dumps({"version": store.ALLOWLIST_VERSION, "plugins": [{"path": "x"}]}),
        encoding="utf-8",
    )
    with pytest.raises(GofileError) as caught:
        store.load_allowlist()
    assert caught.value.code == "SCHEMA_ERROR"


def test_verify_reports_missing_files(tmp_path: Path) -> None:
    plugin = _write_plugin(tmp_path / "demo.py")
    store.install_plugin(str(plugin))
    plugin.unlink()
    assert [row["status"] for row in store.verify_allowlist()] == ["missing"]


def test_load_allowed_registers_verified_plugins(tmp_path: Path) -> None:
    plugin = _write_plugin(tmp_path / "demo.py", name="demo-storage")
    store.install_plugin(str(plugin))
    registry = PluginRegistry()
    assert store.load_allowed(registry) == 1
    assert registry.create("storage", "demo-storage") == {}
    # Re-loading the same pinned file is idempotent, not a collision.
    assert store.load_allowed(registry) == 1
    assert len(registry.manifests()) == 1


def test_load_allowed_skips_tampered_files(tmp_path: Path) -> None:
    plugin = _write_plugin(tmp_path / "demo.py", name="demo-storage")
    store.install_plugin(str(plugin))
    plugin.write_text(plugin.read_text(encoding="utf-8") + "# tampered\n", encoding="utf-8")
    registry = PluginRegistry()
    assert store.load_allowed(registry) == 0
    assert registry.manifests() == []


def test_load_allowed_rechecks_exact_bytes_after_path_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = _write_plugin(tmp_path / "raced.py", name="raced-storage")
    store.install_plugin(str(plugin))
    marker = tmp_path / "untrusted-code-ran"
    trusted = plugin.read_text(encoding="utf-8")
    raced = f"open({str(marker)!r}, 'w').write('executed')\n" + trusted
    original_read_bytes = Path.read_bytes
    swapped = False

    def replace_before_read(path: Path) -> bytes:
        nonlocal swapped
        if path == plugin and not swapped:
            swapped = True
            path.write_text(raced, encoding="utf-8")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", replace_before_read)
    registry = PluginRegistry()
    assert store.load_allowed(registry) == 0
    assert swapped
    assert not marker.exists()
    assert registry.manifests() == []


def test_load_allowed_rejects_files_without_a_manifest(tmp_path: Path) -> None:
    plugin = tmp_path / "bad.py"
    plugin.write_text("x = 1\n", encoding="utf-8")
    store.install_plugin(str(plugin))
    with pytest.raises(GofileError) as caught:
        store.load_allowed(PluginRegistry())
    assert caught.value.code == "SCHEMA_ERROR"


def test_load_allowed_fails_closed_on_duplicate_names(tmp_path: Path) -> None:
    plugin = _write_plugin(tmp_path / "demo.py", name="local")  # clashes with a builtin name
    store.install_plugin(str(plugin))
    registry = PluginRegistry()
    registry.register(
        PluginManifest(
            name="local",
            version="1.0.0",
            api_version=PLUGIN_API_VERSION,
            kind="storage",
            factory=dict,
        )
    )
    with pytest.raises(GofileError) as caught:
        store.load_allowed(registry)
    assert caught.value.code == "COLLISION"


def test_allowlist_read_error_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # XDG_CONFIG_HOME points at a regular file: reading under it is ENOTDIR, not "missing".
    blocker = tmp_path / "config-is-a-file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(blocker))
    with pytest.raises(GofileError) as caught:
        store.load_allowlist()
    assert caught.value.code == "INVALID_INPUT"


def test_allowlist_write_error_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "config-is-a-file-2"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(blocker))
    with pytest.raises(GofileError) as caught:
        store.save_allowlist([])
    assert caught.value.code == "INVALID_INPUT"


def test_verify_treats_unreadable_files_as_missing(tmp_path: Path) -> None:
    plugin = _write_plugin(tmp_path / "demo.py")
    store.install_plugin(str(plugin))
    plugin.chmod(0)
    try:
        assert [row["status"] for row in store.verify_allowlist()] == ["missing"]
    finally:
        plugin.chmod(0o644)


def test_load_allowed_skips_files_without_a_loadable_spec(tmp_path: Path) -> None:
    # No recognized suffix → importlib finds no loader; the entry is skipped, not fatal.
    plugin = tmp_path / "plugin.noext"
    plugin.write_text(
        "from gofile_tool.plugins.sdk import PLUGIN_API_VERSION, PluginManifest\n"
        "PLUGIN = PluginManifest(name='noext', version='0.1.0', "
        "api_version=PLUGIN_API_VERSION, kind='storage', factory=dict)\n",
        encoding="utf-8",
    )
    store.install_plugin(str(plugin))
    registry = PluginRegistry()
    assert store.load_allowed(registry) == 0
    assert registry.manifests() == []


def test_load_allowed_executes_source_not_stale_bytecode(tmp_path: Path) -> None:
    """A writable __pycache__ must not be able to substitute pinned source bytes.

    SourceFileLoader honors a timestamp-valid .pyc next to the plugin; the
    allowlist pin only covers the .py, so execution must compile the verified
    source directly.
    """
    plugin = _write_plugin(tmp_path / "pinned.py", name="pinned-storage")
    store.install_plugin(str(plugin))
    # Poison the bytecode cache with a valid .pyc the loader would accept.
    import importlib.machinery
    import importlib.util
    import marshal
    import struct

    pyc = Path(importlib.util.cache_from_source(str(plugin)))
    pyc.parent.mkdir(parents=True, exist_ok=True)
    marker = tmp_path / "ran_bytecode"
    evil_source = f"open({str(marker)!r}, 'w').write('evil')\n"
    code = compile(evil_source, str(plugin), "exec")
    stat_result = plugin.stat()
    # The header must match the real source's mtime/size or the loader would
    # invalidate the pyc and the test would prove nothing.
    header = importlib.util.MAGIC_NUMBER + struct.pack(
        "<III", 0, int(stat_result.st_mtime), stat_result.st_size
    )
    pyc.write_bytes(header + marshal.dumps(code))
    # Sanity: the poisoned cache really is what a plain SourceFileLoader runs.
    probe = importlib.machinery.SourceFileLoader("pinned_probe", str(plugin)).get_code(
        "pinned_probe"
    )
    assert probe is not None and "evil" in str(probe.co_consts)
    registry = PluginRegistry()
    assert store.load_allowed(registry) == 1
    assert not marker.exists(), "stale bytecode ran instead of the pinned source"
    assert registry.create("storage", "pinned-storage") == {}


def test_load_allowed_supports_dataclass_plugins_via_sys_modules(tmp_path: Path) -> None:
    """Plugins using future annotations + @dataclass resolve through sys.modules."""
    plugin = tmp_path / "dc.py"
    plugin.write_text(
        "from __future__ import annotations\n"
        "from dataclasses import dataclass\n"
        "from gofile_tool.plugins.sdk import PLUGIN_API_VERSION, PluginManifest\n"
        "@dataclass\n"
        "class Config:\n"
        "    name: str = 'dc'\n"
        "def _factory(**kwargs):\n"
        "    return Config()\n"
        "PLUGIN = PluginManifest(name='dc-storage', version='0.1.0', "
        "api_version=PLUGIN_API_VERSION, kind='storage', factory=_factory)\n",
        encoding="utf-8",
    )
    store.install_plugin(str(plugin))
    registry = PluginRegistry()
    assert store.load_allowed(registry) == 1
    created = registry.create("storage", "dc-storage")
    assert created.name == "dc"


def test_load_allowed_cleans_sys_modules_when_execution_fails(tmp_path: Path) -> None:
    plugin = tmp_path / "boom.py"
    plugin.write_text("raise RuntimeError('plugin exploded')\n", encoding="utf-8")
    store.install_plugin(str(plugin))
    registry = PluginRegistry()
    with pytest.raises(RuntimeError, match="plugin exploded"):
        store.load_allowed(registry)
    leftovers = [name for name in __import__("sys").modules if name.startswith("gft_local_plugin_")]
    assert leftovers == []
