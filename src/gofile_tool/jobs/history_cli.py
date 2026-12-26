"""CLI adapter for `gft history`: pass the parsed namespace to the read-only index."""

import json
import os
from argparse import Namespace
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.jobs.history import lookup_uploads


def _export_matches(destination: str, matches: list[dict[str, Any]]) -> dict[str, Any]:
    """Write the matches as JSON Lines to a create-only file and describe what was written."""
    path = Path(destination).expanduser()
    if path.is_symlink():
        raise GofileError("UNSAFE_PATH", "history --export refuses a symlinked destination")
    parent = path.parent if str(path.parent) else Path(".")
    if not parent.is_dir():
        raise GofileError("NOT_FOUND", f"Export directory not found: {parent}")
    payload = b"".join(
        (json.dumps(match, ensure_ascii=True, sort_keys=True) + "\n").encode("utf-8")
        for match in matches
    )
    with SafeStore(parent, {"name": path.name}) as store:
        # `xb` keeps the export create-only, so an existing report is never overwritten.
        with store.open("", "xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    return {"file": str(path), "bytes": len(payload), "lines": len(matches)}


def run_history_command(args: Namespace) -> dict[str, Any]:
    """Return the joined journal index for the query the operator passed."""
    result = lookup_uploads(
        args.root,
        target=args.target,
        size=args.size,
        sha256=args.sha256,
        md5=args.md5,
        limit=args.limit,
    )
    export = getattr(args, "export", None)
    if export:
        result["export"] = _export_matches(str(export), result["matches"])
    return result
