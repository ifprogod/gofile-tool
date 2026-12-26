"""Offline runtime introspection: `gft version`, `gft env`, and `gft support-bundle`.

Every function here runs without a network client and without reading credential bytes:
environment variables are reported by name, a token is reported by source only, and a proxy URL
is reduced to its scheme and host. The support bundle writes what these functions return, so a
bundle can be attached to a bug report without a redaction pass.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
from argparse import Namespace
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as distribution_version
from importlib.resources import files
from importlib.util import find_spec
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from gofile_tool import __version__
from gofile_tool.errors import GofileError

ENTRY_POINTS = ("gft", "gofile-tool", "gf")
MCP_ENTRY_POINT = "gft-mcp"
OPTIONAL_EXTRAS = (("quickjs", "quickjs"), ("crypto", "cryptography"), ("mcp", "mcp"))

# Variables that change behavior. Values are never reported: only whether they are set.
TRACKED_ENVIRONMENT = (
    "GOFILE_TOKEN",
    "GFT_LANG",
    "GFT_POLICY_BYPASS",
    "GFT_INTEROP_SMOKE",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "NO_COLOR",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "XDG_STATE_HOME",
)


def _resolve(raw: str | None, fallback: Path) -> str:
    """Expand `~` in an environment value, or return the fallback when it is unset."""
    return str(Path(raw).expanduser()) if raw else str(fallback)


def _home() -> Path:
    return Path.home()


def _extras() -> dict[str, bool]:
    """Report which optional accelerators are importable in this interpreter."""
    return {name: find_spec(module) is not None for name, module in OPTIONAL_EXTRAS}


def _distribution_version() -> str:
    """Return the installed distribution version, or the embedded package version."""
    try:
        return distribution_version("gofile-tool")
    except PackageNotFoundError:  # pragma: no cover - source checkouts may ship no metadata
        return __version__


def _metadata_stale(installed: str) -> bool:
    """Report a distribution whose metadata disagrees with the running package version."""
    return installed != __version__


def version_report() -> dict[str, Any]:
    """Describe this build: versions, interpreter, install location, and optional extras."""
    installed = _distribution_version()
    return {
        "version": __version__,
        "distribution_version": installed,
        "distribution_metadata_stale": _metadata_stale(installed),
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "executable": sys.executable,
        "package_path": str(Path(str(files("gofile_tool"))).resolve()),
        "entry_points": list(ENTRY_POINTS),
        "mcp_entry_point": MCP_ENTRY_POINT,
        "extras": _extras(),
    }


def _proxy_shape(raw: str | None) -> str | None:
    """Reduce a proxy URL to `scheme://host:port` so credentials never leave the process."""
    if not raw:
        return None
    parts = urlsplit(raw if "://" in raw else "http://" + raw)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}" if host else "<unparsed>"


def _token_source() -> str:
    """Name where the credential would come from, without reading or printing it."""
    for name in ("GOFILE_TOKEN", "GFT_TOKEN"):
        if os.environ.get(name):
            return f"environment:{name}"
    return "none"


def _path_state(path: str | None) -> dict[str, Any]:
    """Describe one configured path without touching its contents."""
    if not path:
        return {"path": None, "exists": False}
    candidate = Path(path)
    return {"path": str(candidate), "exists": candidate.exists()}


def environment_report() -> dict[str, Any]:
    """Describe the resolved configuration an operator would have to know to reproduce a run."""
    from gofile_tool.cache.store import cache_root
    from gofile_tool.cli.profiles.model import default_path
    from gofile_tool.plugins.store import allowlist_path
    from gofile_tool.policy import policy_path

    config_home = _resolve(os.environ.get("XDG_CONFIG_HOME"), _home() / ".config")
    state_home = _resolve(os.environ.get("XDG_STATE_HOME"), _home() / ".local" / "state")
    cache_home = _resolve(os.environ.get("XDG_CACHE_HOME"), _home() / ".cache")
    policy = policy_path()
    profiles = default_path()
    allowlist = allowlist_path()
    return {
        "language": os.environ.get("GFT_LANG") or "en",
        "token_source": _token_source(),
        "proxy": _proxy_shape(os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")),
        "environment": {name: bool(os.environ.get(name)) for name in TRACKED_ENVIRONMENT},
        "xdg": {
            "config_home": config_home,
            "state_home": state_home,
            "cache_home": cache_home,
        },
        "paths": {
            "policy": _path_state(str(policy) if policy else None),
            "profiles": _path_state(str(profiles) if profiles else None),
            "plugin_allowlist": _path_state(str(allowlist)),
            "cache_root": _path_state(str(cache_root())),
        },
        "policy_bypass": bool(os.environ.get("GFT_POLICY_BYPASS")),
        "no_color": bool(os.environ.get("NO_COLOR")),
    }


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def support_bundle(destination: str) -> dict[str, Any]:
    """Write a redacted diagnostics bundle to `destination` and return its manifest."""
    if not destination:
        raise GofileError(
            "INVALID_INPUT",
            "support-bundle requires a destination directory: gft support-bundle -o DIR",
        )
    root = Path(destination).expanduser()
    if root.is_symlink():
        raise GofileError("UNSAFE_PATH", "support-bundle refuses a symlinked destination")
    if root.exists() and not root.is_dir():
        raise GofileError("COLLISION", f"Destination exists and is not a directory: {root}")
    root.mkdir(parents=True, exist_ok=True)
    documents = {
        "version.json": version_report(),
        "environment.json": environment_report(),
    }
    written: list[dict[str, Any]] = []
    for name, payload in documents.items():
        body = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
        path = root / name
        path.write_bytes(body)
        written.append({"file": name, "bytes": len(body), "sha256": _sha256(body)})
    manifest = {
        "gofile_tool_version": __version__,
        "destinations": written,
        "contents": sorted(documents),
        "excluded": [
            "credential bytes (token values, keyring secrets, proxy credentials)",
            "file contents and remote metadata",
        ],
    }
    body = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    (root / "manifest.json").write_bytes(body)
    manifest["bundle"] = str(root)
    manifest["manifest_sha256"] = _sha256(body)
    return manifest


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    """Flatten nested mappings into dotted keys so two reports can be compared key by key."""
    if not isinstance(value, dict):
        return {prefix: value}
    flat: dict[str, Any] = {}
    for key in value:
        joined = f"{prefix}.{key}" if prefix else str(key)
        flat.update(_flatten(value[key], joined))
    return flat


def _comparison_target(target: str) -> Path:
    """Resolve a bundle directory or a report file to the environment document it holds."""
    path = Path(target).expanduser()
    if path.is_dir():
        path = path / "environment.json"
    if not path.is_file():
        raise GofileError("NOT_FOUND", f"Environment report not found: {path}")
    return path


def compare_environments(target: str) -> dict[str, Any]:
    """Compare the current environment report with a previous one, key by key."""
    path = _comparison_target(target)
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise GofileError("SCHEMA_ERROR", f"Not a JSON document: {path}") from None
    if not isinstance(previous, dict) or "paths" not in previous:
        raise GofileError(
            "SCHEMA_ERROR",
            f"{path} is not an environment report; expected the environment.json from "
            "`gft support-bundle`",
        )
    current = _flatten(environment_report())
    before = _flatten(previous)
    changed = {
        key: {"before": before[key], "after": current[key]}
        for key in sorted(set(before) & set(current))
        if before[key] != current[key]
    }
    return {
        "compared_with": str(path),
        "added": {key: current[key] for key in sorted(set(current) - set(before))},
        "removed": {key: before[key] for key in sorted(set(before) - set(current))},
        "changed": changed,
        "differences": len(changed) + len(set(current) ^ set(before)),
        "identical": not changed and set(current) == set(before),
    }


def run_introspection(args: Namespace) -> dict[str, Any]:
    """Run one introspection command and return its payload."""
    diff = getattr(args, "diff", None)
    if diff and args.cmd != "env":
        raise GofileError("INVALID_INPUT", "--diff is only available for `gft env`")
    if args.cmd == "version":
        return version_report()
    if args.cmd == "env":
        report = environment_report()
        if diff:
            report["diff"] = compare_environments(str(diff))
        return report
    out = getattr(args, "out", None)
    return support_bundle(str(out) if out and out != "." else "")
