"""`gft plugin` — hash-pinned local plugin management (install, list, verify)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any, NoReturn

from gofile_tool.cli.parser.help_format import GftHelpFormatter
from gofile_tool.errors import GofileError
from gofile_tool.plugins.store import install_plugin, load_allowed, verify_allowlist


class _PluginParser(argparse.ArgumentParser):
    formatter_class = GftHelpFormatter

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # `argparse.ArgumentParser.__init__` copies `formatter_class` onto the instance, so a
        # class attribute alone would be ignored; inject it before the base constructor runs.
        kwargs.setdefault("formatter_class", GftHelpFormatter)
        super().__init__(*args, **kwargs)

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
    parser = _PluginParser(
        prog="gft plugin",
        description=__doc__,
        epilog="Example: gft plugin list --json",
    )
    # Global contract flag: every command documents `--json`. The flag is repeated on the
    # subparsers because argparse resolves options after the action name there.
    output = _PluginParser(add_help=False)
    output.add_argument("--json", action="store_true", help="print the stable JSON envelope")
    parser.add_argument("--json", action="store_true", help="print the stable JSON envelope")
    sub = parser.add_subparsers(dest="action", required=True, help="plugin operation to run")
    install = sub.add_parser("install", parents=[output], help="pin a local plugin file by SHA-256")
    install.add_argument("file", help="path to the plugin Python file")
    sub.add_parser(
        "list",
        parents=[output],
        help="list built-in, entry-point, and allowlisted plugins with pin status",
    )
    sub.add_parser("verify", parents=[output], help="re-hash every allowlisted plugin file")
    return parser


def _render_human(action: str, data: Any, stream: Any) -> None:
    """Print one plugin action for a terminal: a plugin table or key/value lines."""
    if action == "list" and isinstance(data, dict):
        plugins = data.get("plugins") or []
        stream.write(f"{'NAME':28}  {'KIND':12}  VERSION\n")
        for item in plugins:
            stream.write(
                f"{str(item.get('name', '')):28}  {str(item.get('kind', '')):12}  "
                f"{item.get('version', '')}\n"
            )
        allowlist = data.get("allowlist") or []
        stream.write(f"{len(plugins)} plugin(s); {len(allowlist)} pinned file(s)\n")
        return
    if isinstance(data, dict):
        for key in sorted(data):
            stream.write(f"{key}: {data[key]}\n")
        return
    stream.write(f"{data}\n")


def _emit(envelope: dict[str, Any], *, json_mode: bool, action: str) -> None:
    """Print the envelope as JSON, or a terminal-friendly rendering of its payload."""
    if json_mode or not sys.stdout.isatty():
        print(json.dumps(envelope, sort_keys=True))
        return
    if not envelope["ok"]:
        error = envelope["error"] or {}
        print(f"{error.get('code')}: {error.get('message')}", file=sys.stderr)
        return
    _render_human(action, envelope["data"], sys.stdout)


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
    """Run one `gft plugin` action, print its envelope, and return the exit code."""
    parser = plugin_parser()
    json_mode = bool(argv) and "--json" in list(argv or ())
    action = ""
    try:
        args = parser.parse_args(argv)
        action = args.action
        json_mode = json_mode or bool(args.json)
        if args.action == "install":
            data: object = install_plugin(args.file)
        elif args.action == "list":
            data = _list_data()
        else:
            data = {"ok": True, "results": verify_allowlist()}
        envelope = {
            "schema_version": "1",
            "ok": True,
            "command": "plugin",
            "data": data,
            "error": None,
            "warnings": [],
        }
        _emit(envelope, json_mode=json_mode, action=action)
        return 0
    except GofileError as error:
        envelope = {
            "schema_version": "1",
            "ok": False,
            "command": "plugin",
            "data": None,
            "error": error.as_dict(),
            "warnings": [],
        }
        _emit(envelope, json_mode=json_mode, action=action)
        return error.exit_code
