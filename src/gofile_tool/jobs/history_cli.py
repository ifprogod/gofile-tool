"""CLI adapter for `gft history`: pass the parsed namespace to the read-only index."""

from argparse import Namespace
from typing import Any

from gofile_tool.jobs.history import lookup_uploads


def run_history_command(args: Namespace) -> dict[str, Any]:
    """Return the joined journal index for the query the operator passed."""
    return lookup_uploads(
        args.root,
        target=args.target,
        size=args.size,
        sha256=args.sha256,
        md5=args.md5,
        limit=args.limit,
    )
