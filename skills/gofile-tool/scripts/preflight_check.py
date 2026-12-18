#!/usr/bin/env python3
"""Offline and optional live preflight readiness check for AI agents using `gofile-tool`."""

import argparse
import json
from collections.abc import Sequence
from typing import Optional

from gofile_tool import Gofile, GofileError
from gofile_tool.authentication.token_file import read_token_file
from gofile_tool.diagnostics import local_report


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the local preflight report and optional live check, print JSON, return the code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=".", help="Target output directory to validate")
    parser.add_argument("--token-file", help="Optional 0600 token file for live QuickJS/API check")
    parser.add_argument(
        "--auth-mode",
        choices=("auto", "quickjs", "browser", "api"),
        default="auto",
        help="Website-token mode when --token-file is supplied (default: auto)",
    )
    args = parser.parse_args(argv)
    try:
        report = local_report(args.out)
        result: dict[str, object] = {"ok": True, "local": report}
        if args.token_file:
            token = read_token_file(args.token_file)
            with Gofile(token=token, auth_mode=args.auth_mode) as client:
                result["quota"] = client.quota()
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (GofileError, OSError) as exc:
        err = (
            exc
            if isinstance(exc, GofileError)
            else GofileError("FILESYSTEM_ERROR", str(exc.strerror or exc))
        )
        print(json.dumps({"ok": False, "error": err.as_dict()}, sort_keys=True))
        return err.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
