"""Download through the CLI and validate its JSON response before using results."""

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from typing import Optional


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("content", help="authorized Gofile content code or URL")
    parser.add_argument("--output", default="downloads")
    args = parser.parse_args(argv)
    try:
        process = subprocess.run(
            ["gft", "download", args.content, "-o", args.output, "--json", "--deadline", "120"],
            capture_output=True,
            text=True,
            timeout=130,
        )
    except subprocess.TimeoutExpired:
        print(
            "CLI process exceeded the outer timeout; inspect partial output before retrying.",
            file=sys.stderr,
        )
        return 4
    except OSError:
        print("Cannot start gft; check the active environment and PATH.", file=sys.stderr)
        return 6
    try:
        response = json.loads(process.stdout)
        if process.returncode or response["ok"] is not True:
            print("Download failed; inspect the CLI error code before retrying.", file=sys.stderr)
            return process.returncode if process.returncode > 0 else 6
        files = response["data"]["files"]
        if not isinstance(files, list) or any(item["ok"] is not True for item in files):
            raise ValueError("Invalid success response")
        paths = [item["path"] for item in files]
        if not all(isinstance(path, str) for path in paths):
            raise ValueError("Invalid output paths")
    except (ValueError, KeyError, TypeError):
        print(
            "Unexpected CLI response; verify the installed version and JSON schema.",
            file=sys.stderr,
        )
        return 6
    print(json.dumps(paths, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
