"""Create and verify local unsigned release provenance; never publish or attest.

The document lists each artifact with its SHA-256, byte length and type, plus the commit and the
build command that produced it, so a reader can tell whether two files came from the same build.
`--verify` re-hashes the artifacts and compares them with a document already on disk, which is
the half that catches a swapped file.

Nothing here signs anything. It writes a local JSON record, needs no credential, contacts no
service, and cannot publish: PyPI provenance comes from Trusted Publishing in `release.yml`, and
this file only makes a local build auditable.

Exit codes: `0` written or verified, `1` verification failed, a requested commit is missing, or
the artifact directory has no distributions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _record(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("artifact path must be a regular non-symlink file")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"sha256": digest.hexdigest(), "size": path.stat().st_size}


def build_manifest(artifacts: Path, commit: str, command: str) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("commit must be a full lowercase Git object ID")
    paths = sorted([*artifacts.glob("*.whl"), *artifacts.glob("*.tar.gz")])
    if not paths:
        raise ValueError("no wheel or source distribution artifacts")
    return {
        "schema_version": 1,
        "signed": False,
        "source_commit": commit,
        "build_command": command,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "artifacts": {path.name: _record(path) for path in paths},
    }


def verify_manifest(path: Path, artifacts: Path) -> None:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise ValueError("unsupported provenance format")
    if manifest.get("signed") is not False:
        raise ValueError("this verifier cannot authenticate signed provenance")
    if not isinstance(manifest.get("source_commit"), str) or not re.fullmatch(
        r"[0-9a-f]{40}", manifest["source_commit"]
    ):
        raise ValueError("invalid source commit")
    records = manifest.get("artifacts")
    if not isinstance(records, dict) or not records:
        raise ValueError("missing artifact records")
    expected = {p.name for p in [*artifacts.glob("*.whl"), *artifacts.glob("*.tar.gz")]}
    if set(records) != expected:
        raise ValueError("artifact set or path mismatch")
    for name, record in records.items():
        if not isinstance(name, str) or Path(name).name != name:
            raise ValueError("unsafe artifact path")
        if record != _record(artifacts / name):
            raise ValueError("artifact hash or size mismatch: " + name)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--commit")
    parser.add_argument("--build-command", default="python -m build --no-isolation")
    parser.add_argument("--output", type=Path, default=Path("PROVENANCE.json"))
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.verify:
            verify_manifest(args.verify, args.artifacts)
        else:
            manifest = build_manifest(args.artifacts, args.commit or "", args.build_command)
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(manifest, stream, indent=2, sort_keys=True)
                stream.write("\n")
        return 0
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
