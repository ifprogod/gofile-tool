#!/usr/bin/env python3
"""Record actual build/test host facts; this file is not a signed attestation.

A release record is worth exactly as much as the environment behind it, so this script writes
one JSON document describing the machine that produced an artifact: interpreter and compiler,
platform and kernel, CPU count, and the commit it was asked about. It records observations and
claims nothing about them being trustworthy.

It deliberately does not sign, notarize, or upload anything: provenance that matters comes from
the workflow's OIDC identity (`release.yml`), and a local file cannot speak for that. Treat the
output as a lab notebook entry, not an attestation.

Exit codes: `0` evidence written, `1` the output path could not be written.
"""

import argparse
import json
import os
import platform
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Optional


def observe(commit: str) -> dict[str, object]:
    if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
        raise ValueError("Expected a full lowercase source commit hash")
    return {
        "evidence_schema_version": 1,
        "source_commit": commit,
        "host_os": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "hosted_environment_claim": os.environ.get("GITHUB_ACTIONS") == "true",
        "signed_attestation": False,
        "independent_review": False,
        "scope": "Observed host facts only; no service/native feature/SLO/signature certification",
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        payload = observe(args.commit)
        with Path(args.output).open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.write("\n")
        print(json.dumps(payload, sort_keys=True))
        return 0
    except (ValueError, OSError):
        print("Environment evidence failed; no output was overwritten.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
