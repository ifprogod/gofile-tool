"""`gft plugin` — hash-pinned local plugin management (install, list, verify)."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from typing import NoReturn

from gofile_tool.errors import GofileError
from gofile_tool.plugins.store import install_plugin, load_allowed, verify_allowlist


class _PluginParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        """Reject invalid arguments with `GofileError` instead of echoing them.

        argparse's message embeds the offending argv (e.g. ``unrecognized
        arguments: --token SECRET``); forwarding it would print the secret into
        the JSON envelope, so the response is a fixed safe hint instead.
        """
        raise GofileError(
            "INVALID_INPUT",
            "Invalid gft plugin arguments; run `gft plugin --help` for usage",
        )


def plugin_parser() -> argparse.ArgumentParser:
    """Build the `gft plugin` parser for the hash-pinned plugin allowlist."""
    parser = _PluginParser(prog="gft plugin", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    install = sub.add_parser("install", help="pin a local plugin file by SHA-256")
    install.add_argument("file", help="path to the plugin Python file")
    sub.add_parser(
        "list",
        help="list built-in, entry-point, and allowlisted plugins with pin status",
    )
    sub.add_parser("verify", help="re-hash every allowlisted plugin file")
    return parser


def _list_data() -> dict[str, object]:
    """Register built-ins, entry points, and verified local plugins, then report them."""
    from gofile_tool.plugins.builtins import BUILTIN_MANIFESTS
    from gofile_tool.plugins.sdk import PLUGIN_API_VERSION, default_registry

    registry = default_registry()
    for manifest in BUILTIN_MANIFESTS:
        if not any(item.name == manifest.name for item in registry.manifests(manifest.kind)):
            registry.register(manifest)
    registry.discover()  # entry-point group `gofile_tool.plugins` (fail-closed)
    load_allowed(registry)  # only files whose SHA-256 matches their pin
    return {
        "ok": True,
        "api_version": PLUGIN_API_VERSION,
        "plugins": [
            {
                "name": item.name,
                "kind": item.kind,
                "version": item.version,
                "api": item.api_version,
            }
            for item in registry.manifests()
        ],
        "allowlist": verify_allowlist(),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Run one `gft plugin` action, print its JSON envelope, and return the exit code."""
    parser = plugin_parser()
    try:
        args = parser.parse_args(argv)
        if args.action == "install":
            data: object = install_plugin(args.file)
        elif args.action == "list":
            data = _list_data()
        else:
            data = {"ok": True, "results": verify_allowlist()}
        print(
            json.dumps(
                {
                    "schema_version": "1",
                    "ok": True,
                    "command": "plugin",
                    "data": data,
                    "error": None,
                    "warnings": [],
                },
                sort_keys=True,
            )
        )
        return 0
    except GofileError as error:
        print(
            json.dumps(
                {
                    "schema_version": "1",
                    "ok": False,
                    "command": "plugin",
                    "data": None,
                    "error": error.as_dict(),
                    "warnings": [],
                },
                sort_keys=True,
            )
        )
        return error.exit_code
