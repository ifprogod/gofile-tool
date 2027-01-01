"""Build an MCP Bundle (`.mcpb`) for one-click installs and directory uploads.

An `.mcpb` is a zip holding ``manifest.json`` plus a small launcher. Hosts that cannot run
``pip`` (Claude Desktop and the directories that ingest bundles) unpack it, read the
manifest, and start the server through ``uvx`` — so the bundle pins the exact release it
was built from instead of resolving "latest" at install time.

The manifest is derived from this checkout: the version comes from
``gofile_tool.__version__``, the operator settings from the launcher's own flags, and the
tool list from the live registrations, so the bundle cannot describe a surface the server
does not publish.

Usage::

    python tools/quality/build_mcp_bundle.py                 # writes dist/mcpb + the .mcpb
    python tools/quality/build_mcp_bundle.py --json          # machine-readable summary
    python tools/quality/build_mcp_bundle.py --validate      # also run `mcpb validate` if npx exists

The bundle holds no credentials: the token is a ``user_config`` entry the host fills in,
and the value never appears in the manifest.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
#: Fixed timestamp so two builds of the same tree produce byte-identical archives.
_BUILD_STAMP = (2026, 1, 1, 0, 0, 0)

MANIFEST_TEMPLATE: dict[str, Any] = {
    "manifest_version": "0.3",
    "name": "gofile-tool",
    "display_name": "Gofile Tool",
    "author": {"name": "hieu", "url": "https://github.com/ifprogod"},
    "homepage": "https://ifprogod.github.io/gofile-tool/",
    "documentation": "https://ifprogod.github.io/gofile-tool/guides/mcp/",
    "license": "MIT",
    "keywords": ["gofile", "upload", "download", "backup", "files"],
    "server": {"type": "python", "entry_point": "server/main.py"},
    "user_config": {
        "read_root": {
            "type": "string",
            "title": "Read root",
            "description": "Existing directory the server may read from (required by gft-mcp).",
            "required": True,
        },
        "token": {
            "type": "string",
            "title": "Gofile account token",
            "description": "Optional. Required only for the network, account, and upload tools.",
            "sensitive": True,
            "required": False,
        },
        "allow_network": {
            "type": "boolean",
            "title": "Enable network tools",
            "description": "Register the remote Gofile tools (requires the token above).",
            "default": False,
        },
    },
}

LAUNCHER = '''"""Fallback launcher for hosts that unpack this bundle.

Delegates to the exact release this bundle was built from, through uvx, so the installed
server cannot drift from the manifest. Requires `uv` (https://docs.astral.sh/uv/).
"""

import os
import shutil
import sys

PINNED = "gofile-tool=={version}"
_TRUTHY = {"1", "true", "yes", "on"}


def grants_from_env() -> list:
    """Return the launcher flags implied by the bundle settings the host filled in."""
    flags = []
    if os.environ.get("GFT_BUNDLE_ALLOW_NETWORK", "").strip().lower() in _TRUTHY:
        flags.append("--allow-network")
    return flags


def main() -> int:
    """Exec `gft-mcp` from the pinned release with the host's arguments appended."""
    uvx = shutil.which("uvx")
    if uvx is None:
        print(
            "This bundle needs `uv`: install it from https://docs.astral.sh/uv/ and retry.",
            file=sys.stderr,
        )
        return 2
    argv = [uvx, "--from", PINNED, "gft-mcp", *grants_from_env(), *sys.argv[1:]]
    os.execv(uvx, argv)
    return 0  # pragma: no cover - execv never returns


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _version() -> str:
    """Return the runtime version this checkout publishes."""
    from gofile_tool import __version__

    return str(__version__)


def _tool_names() -> list[str]:
    """Return the tools the full grant publishes, read from the live server."""
    import asyncio

    from gofile_tool.integrations.mcp.server import create_server

    with tempfile.TemporaryDirectory() as root:
        grants: dict[str, Any] = {
            "download_root": Path(root),
            "allow_network": True,
            "allow_account": True,
            "allow_tree": True,
            "allow_pack": True,
            "allow_repo": True,
            "allow_resources": True,
            "allow_upload": True,
            "upload_folder_id": "BundleRootFolder1",
            "token": "bundle-token",
        }
        server = create_server(Path(root), **grants)
        return [tool.name for tool in asyncio.run(server.list_tools())]


def build_manifest(version: str) -> dict[str, Any]:
    """Return the manifest for `version`, derived from this checkout."""
    manifest: dict[str, Any] = json.loads(json.dumps(MANIFEST_TEMPLATE))
    manifest["version"] = version
    manifest["description"] = (
        "Local-first MCP server for Gofile: plan and verify uploads, inspect content trees, "
        "audit quota and duplicates, and download into an operator-granted root."
    )
    # Grants travel as environment values because a boolean ``user_config`` entry cannot be
    # spliced into an argv list: the launcher reads them back in ``server/main.py``.
    manifest["server"]["mcp_config"] = {
        "command": "python3",
        "args": ["${__dirname}/server/main.py", "--read-root", "${user_config.read_root}"],
        "env": {
            "GOFILE_TOKEN": "${user_config.token}",
            "GFT_BUNDLE_ALLOW_NETWORK": "${user_config.allow_network}",
        },
    }
    manifest["tools_summary"] = _tool_names()
    return manifest


def write_bundle(version: str, target: Path) -> tuple[Path, Path]:
    """Write the bundle directory and archive; return `(directory, archive)`."""
    staging = DIST / "mcpb"
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "server").mkdir(parents=True)
    manifest = build_manifest(version)
    # `mcpb` forbids `inputSchema` inside a tool entry, and Smithery's uploader then rejects a
    # bundle whose tools lack it, so the manifest declares no tools at all: the surface is
    # read from the running server instead of being duplicated here.
    summary = manifest.pop("tools_summary")
    (staging / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (staging / "server" / "main.py").write_text(
        LAUNCHER.replace("{version}", version), encoding="utf-8"
    )
    (staging / "tools.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")

    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(("manifest.json", "server/main.py", "tools.txt")):
            info = zipfile.ZipInfo(name, date_time=_BUILD_STAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, (staging / name).read_bytes())
    return staging, target


def validate(manifest: Path) -> str:
    """Run `mcpb validate` on the manifest when node is available; return the outcome."""
    npx = shutil.which("npx")
    if npx is None:
        return "skipped: npx is not installed"
    completed = subprocess.run(
        [npx, "-y", "@anthropic-ai/mcpb", "validate", str(manifest)],
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )
    output = [
        line.strip()
        for line in (completed.stdout + completed.stderr).splitlines()
        if line.strip() and not line.startswith("npm notice")
    ]
    return f"exit={completed.returncode}" + (f" | {output[-1]}" if output else "")


def main(argv: Sequence[str] | None = None) -> int:
    """Build the bundle for this checkout and report where it landed."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--output", type=Path, default=None, help="archive path override")
    parser.add_argument("--validate", action="store_true", help="also run `mcpb validate`")
    parser.add_argument("--json", action="store_true", help="print the summary as JSON")
    args = parser.parse_args(argv)

    version = _version()
    target = args.output or DIST / f"gofile-tool-{version}.mcpb"
    staging, archive = write_bundle(version, target)
    summary: dict[str, Any] = {
        "version": version,
        "directory": str(staging.relative_to(ROOT)),
        "archive": str(archive.relative_to(ROOT)),
        "bytes": archive.stat().st_size,
        "tools": _tool_names(),
        "secrets_in_manifest": False,
    }
    if args.validate:
        summary["validation"] = validate(staging / "manifest.json")
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(f"built {summary['archive']} ({summary['bytes']} bytes) for gofile-tool {version}")
        print(f"  tools declared in tools.txt: {len(summary['tools'])}")
        if "validation" in summary:
            print(f"  mcpb validate: {summary['validation']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
