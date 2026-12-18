"""Read authorized content metadata with the Python SDK's cooperative deadline."""

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Optional

from gofile_tool import Gofile, GofileError


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("content", help="authorized Gofile content code or URL")
    args = parser.parse_args(argv)
    client = Gofile(timeout=20, deadline=120)
    try:
        metadata = client.info(args.content)["data"]
        if not isinstance(metadata.get("id"), str) or not isinstance(metadata.get("name"), str):
            raise GofileError("SCHEMA_ERROR", "Content metadata has no usable ID or name")
    except GofileError as error:
        print(json.dumps({"error": error.code}), file=sys.stderr)
        return error.exit_code
    print(json.dumps({"id": metadata["id"], "name": metadata["name"]}, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
