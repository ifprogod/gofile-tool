#!/usr/bin/env python3
"""Cross-platform idle lockfile cleaner delegating to `gofile_tool.filesystem.store`."""

import argparse
import json
from collections.abc import Sequence
from typing import Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import clean_idle_locks


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Sweep idle lock files and print the result as JSON; return the exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", help="Optional directory to sweep for legacy locks")
    args = parser.parse_args(argv)
    try:
        summary = clean_idle_locks(args.target)
        print(json.dumps({"ok": True, "data": summary}, indent=2, sort_keys=True))
        return 0
    except GofileError as exc:
        print(json.dumps({"ok": False, "error": exc.as_dict()}, sort_keys=True))
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
