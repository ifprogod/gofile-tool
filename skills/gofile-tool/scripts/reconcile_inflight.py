#!/usr/bin/env python3
"""Safe JSON + SQLite WAL upload journal reconciliation helper for AI agents."""

import argparse
import json
from collections.abc import Sequence
from typing import Optional

from gofile_tool import Gofile, GofileError
from gofile_tool.authentication.token_file import read_token_file
from gofile_tool.jobs.reconcile import reconcile_upload_job


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Reconcile one upload journal, print the summary as JSON, and return the exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--job-dir", required=True, help="Upload job directory (`json` or `sqlite`)"
    )
    parser.add_argument("--token-file", required=True, help="Private 0600 owner token file")
    parser.add_argument(
        "--auth-mode",
        choices=("auto", "quickjs", "browser", "api"),
        default="auto",
        help="Website-token mode (default: auto)",
    )
    parser.add_argument("--apply", action="store_true", help="Persist reconciled journal state")
    args = parser.parse_args(argv)
    try:
        token = read_token_file(args.token_file)
        with Gofile(token=token, auth_mode=args.auth_mode) as client:
            summary = reconcile_upload_job(client, args.job_dir, apply=args.apply)
        print(json.dumps({"ok": True, "data": summary}, indent=2, sort_keys=True))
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
