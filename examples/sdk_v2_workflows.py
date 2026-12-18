"""Demonstrate Python SDK v2 (`0.2.3`): QuickJS, TokenPool, streaming, sync, and dedup."""

import argparse
import io
import json
import sys
from collections.abc import Sequence
from typing import Optional

from gofile_tool import Gofile, GofileError
from gofile_tool.authentication.token_file import read_token_file
from gofile_tool.authentication.token_pool import read_token_pool_file


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token-file", help="private 0600 account token file")
    parser.add_argument("--token-pool", help="private 0600 multi-token pool file")
    parser.add_argument(
        "--auth-mode",
        choices=("auto", "quickjs", "browser", "api"),
        default="auto",
        help="website-token provider mode (default: auto)",
    )
    parser.add_argument("--dedup-folder", help="optional owned folder UUID to audit duplicates")
    parser.add_argument("--stream-folder", help="optional owned folder UUID for memory stream demo")
    args = parser.parse_args(argv)

    token = read_token_file(args.token_file) if args.token_file else None
    pool = read_token_pool_file(args.token_pool) if args.token_pool else None
    seen_bytes = 0

    def on_progress(_chunk: int, cumulative: int) -> None:
        nonlocal seen_bytes
        seen_bytes = cumulative

    try:
        with Gofile(
            token=token,
            token_pool=pool,
            auth_mode=args.auth_mode,
            progress_callback=on_progress,
        ) as client:
            summary: dict[str, object] = {"quota": client.quota()}
            if args.dedup_folder:
                summary["dedup"] = client.dedup(args.dedup_folder, recursive=True, apply=False)
            if args.stream_folder:
                payload = io.BytesIO(b"hello from gofile-tool 0.2.3 SDK v2\n")
                summary["stream_upload"] = client.stream_upload(
                    payload,
                    "sdk-v2-demo.txt",
                    folder_id=args.stream_folder,
                )
            summary["transferred_bytes"] = seen_bytes
            print(json.dumps(summary, indent=2, sort_keys=True))
            return 0
    except GofileError as error:
        print(json.dumps({"error": error.code}), file=sys.stderr)
        return error.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
