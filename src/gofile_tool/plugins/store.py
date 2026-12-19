"""Hash-pinned allowlist for local plugin files (`gft plugin install|verify`).

An installed plugin is a local Python file whose absolute path and SHA-256 are
pinned in ``$XDG_CONFIG_HOME/gofile-tool/gft.plugins.allow.json``. Only files
whose current hash matches their pin are ever loaded; a corrupted allowlist fails
closed with `SCHEMA_ERROR` instead of silently allowing everything.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import types
from importlib.machinery import SOURCE_SUFFIXES
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError

ALLOWLIST_NAME = "gft.plugins.allow.json"
ALLOWLIST_VERSION = 1


def allowlist_path() -> Path:
    """Return the allowlist file path honoring ``$XDG_CONFIG_HOME``."""
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "gofile-tool" / ALLOWLIST_NAME


def sha256_file(path: Path) -> str:
    """Return the lowercase hex SHA-256 of `path`, streaming in 1 MiB blocks."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_allowlist() -> list[dict[str, Any]]:
    """Return the pinned plugin entries; a missing file is empty, a corrupt one fails closed."""
    path = allowlist_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise GofileError("INVALID_INPUT", f"Cannot read plugin allowlist: {exc}") from exc
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        raise GofileError("SCHEMA_ERROR", "Plugin allowlist is not valid JSON") from exc
    if (
        not isinstance(doc, dict)
        or doc.get("version") != ALLOWLIST_VERSION
        or not isinstance(doc.get("plugins"), list)
    ):
        raise GofileError("SCHEMA_ERROR", "Plugin allowlist must be a versioned plugin list")
    entries: list[dict[str, Any]] = []
    for item in doc["plugins"]:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("path"), str)
            or not item["path"]
            or not isinstance(item.get("sha256"), str)
            or len(item["sha256"]) != 64
        ):
            raise GofileError("SCHEMA_ERROR", "Plugin allowlist entries need path and sha256")
        entries.append(
            {
                "path": item["path"],
                "sha256": item["sha256"],
                "installed_at": str(item.get("installed_at") or ""),
            }
        )
    return entries


def save_allowlist(entries: list[dict[str, Any]]) -> None:
    """Persist the allowlist atomically (write temp file, then replace)."""
    path = allowlist_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": ALLOWLIST_VERSION, "plugins": entries}
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        raise GofileError("INVALID_INPUT", f"Cannot write plugin allowlist: {exc}") from exc


def install_plugin(source: str) -> dict[str, Any]:
    """Pin `source` into the allowlist; re-installing refreshes the pin for that path."""
    src = Path(source).expanduser()
    if not src.is_file():
        raise GofileError("INVALID_INPUT", f"Plugin file not found: {source}")
    resolved = str(src.resolve())
    digest = sha256_file(src)
    entries = [item for item in load_allowlist() if item["path"] != resolved]
    entry = {
        "path": resolved,
        "sha256": digest,
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    entries.append(entry)
    save_allowlist(entries)
    return dict(entry, ok=True)


def verify_allowlist() -> list[dict[str, Any]]:
    """Re-hash every pinned file; each entry reports `ok`, `missing`, or `mismatch`."""
    results: list[dict[str, Any]] = []
    for item in load_allowlist():
        path = Path(item["path"])
        status = {"path": item["path"], "sha256": item["sha256"]}
        if not path.is_file():
            results.append(dict(status, status="missing"))
            continue
        try:
            current = sha256_file(path)
        except OSError:
            results.append(dict(status, status="missing"))
            continue
        results.append(dict(status, status="ok" if current == item["sha256"] else "mismatch"))
    return results


def load_allowed(registry: Any) -> int:
    """Register every hash-verified allowlisted plugin; mismatched or corrupt files are skipped.

    Each file must expose a module-level ``PLUGIN`` attribute holding a
    `PluginManifest`; registration failures (duplicates, incompatible API) fail closed.
    """
    from gofile_tool.plugins.sdk import PluginManifest

    loaded = 0
    for item in verify_allowlist():
        if item["status"] != "ok":
            continue
        path = Path(item["path"])
        if path.suffix not in SOURCE_SUFFIXES:
            # No recognized Python source loader would pick this file up; keep
            # the entry skipped (nothing executes, the pin still records it).
            continue
        # Read once and verify the exact bytes that will be compiled. The
        # earlier path-based check can race with a writer replacing the file;
        # never execute bytes that do not match the stored pin.
        source = path.read_bytes()
        if hashlib.sha256(source).hexdigest() != item["sha256"]:
            continue
        # Execute these verified source bytes directly: SourceFileLoader may
        # silently run a timestamp-valid `.pyc` from a writable adjacent
        # `__pycache__` instead of the bytes whose SHA-256 matched the pin.
        module_name = f"gft_local_plugin_{loaded}"
        module = types.ModuleType(module_name)
        module.__file__ = str(path)
        # Register before executing: `dataclasses` resolves string annotations
        # through sys.modules, so plugins using `from __future__ import
        # annotations` + @dataclass fail to import without this entry.
        sys.modules[module_name] = module
        try:
            code = compile(source, str(path), "exec")
            exec(code, module.__dict__)  # nosec S102  # allowlisted, hash-pinned plugin body
            manifest = getattr(module, "PLUGIN", None)
            if not isinstance(manifest, PluginManifest):
                raise GofileError(
                    "SCHEMA_ERROR", f"Plugin file {path} must expose a PLUGIN PluginManifest"
                )
            registry.register(manifest, skip_identical=True)
        except BaseException:
            sys.modules.pop(module_name, None)
            raise
        loaded += 1
    return loaded
