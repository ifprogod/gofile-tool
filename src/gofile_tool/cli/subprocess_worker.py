"""Run as an internal watchdog child; read arguments and optional credentials from stdin."""

import json
import sys
from typing import Optional, cast

from gofile_tool.cli.engine import run


def _parse_request(payload: object) -> tuple[list[str], Optional[str]]:
    """Accept legacy argv lists or the private stdin credential envelope."""
    if isinstance(payload, list) and all(isinstance(item, str) for item in payload):
        return cast(list[str], payload), None
    if isinstance(payload, dict) and set(payload) == {"argv", "token"}:
        argv = payload["argv"]
        token = payload["token"]
        if (
            isinstance(argv, list)
            and all(isinstance(item, str) for item in argv)
            and isinstance(token, str)
        ):
            return cast(list[str], argv), token
    raise ValueError("Invalid supervised worker request")


def main() -> int:
    """Run the supervised request from stdin, print its envelope, and return the exit code."""
    # The supervised worker is the process that actually handles credentials and
    # performs the transfer, so it needs the same core-dump lockdown the direct
    # CLI entry point applies (runner.main).
    from gofile_tool.process_hardening import harden_process

    harden_process()

    argv, token_override = _parse_request(json.load(sys.stdin))
    if token_override is None:
        envelope, code, _ = run(argv)
    else:
        envelope, code, _ = run(argv, token_override=token_override)
    print(json.dumps(envelope, ensure_ascii=True), flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
