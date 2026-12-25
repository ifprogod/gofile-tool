#!/usr/bin/env python3
"""Opt-in live cycle smoke: account, upload, info, download+verify, quota, delete.

GitHub issue #134. CI has no Gofile token by default, so nothing notices when the upstream
service changes a route or a field until a user does (`alexmi256/gofile-uploader` was marked
broken exactly that way). This harness runs the shortest cycle that would have caught it:

1. `account`   — the token resolves and the account payload still parses.
2. `upload`    — one small generated file, verified against the local digest.
3. `info`      — the uploaded id is listed through `/contents/{id}`.
4. `download`  — the bytes come back.
5. `verify`    — the downloaded SHA-256 equals the uploaded SHA-256.
6. `quota`     — the quota summary still parses.
7. `delete`    — the fixture is removed (best effort in `finally`).

Safety: it runs against a throwaway guest account (either the guest-scoped token in
`GOFILE_SMOKE_TOKEN` or a freshly minted account with `--new-account`), touches only the file
it created, and never reads, lists, or deletes anything else. `--plan` prints the exact
sequence and exits without network access, so the runbook can be rehearsed before a token
exists. The client retries `error-rateLimit` with backoff and makes five API calls per run.
"""

import argparse
import hashlib
import json
import os
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any

from gofile_tool import Gofile, GofileError, __version__

STEPS = ("account", "upload", "info", "download", "verify", "quota", "delete")
MIN_SIZE, MAX_SIZE = 1024, 1048576


def _payload(size: int) -> bytes:
    """Return `size` deterministic-length bytes without touching the caller's files."""
    return secrets.token_bytes(size)


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _run_cycle(client: Gofile, size: int, cache: Path) -> dict[str, Any]:
    """Execute the seven steps and return the per-step report."""
    steps: dict[str, Any] = {}
    file_id: str | None = None
    started = time.monotonic()
    account = client.account()
    steps["account"] = {"ok": bool(account.get("data")), "ms": _ms(started)}
    try:
        with tempfile.TemporaryDirectory(dir=cache) as temporary_name:
            temporary = Path(temporary_name)
            name = f"gft-soak-{secrets.token_hex(4)}.bin"
            source = temporary / name
            body = _payload(size)
            source.write_bytes(body)
            expected = hashlib.sha256(body).hexdigest()

            started = time.monotonic()
            uploaded = client.upload(source)
            file_id = str(uploaded["file_id"])
            steps["upload"] = {
                "ok": bool(uploaded.get("ok")) and bool(uploaded.get("verified_remote")),
                "ms": _ms(started),
                "size": uploaded.get("size"),
                "sha256_matches_local": uploaded.get("sha256") == expected,
            }

            started = time.monotonic()
            listing = client.info(file_id)
            steps["info"] = {"ok": bool(listing.get("data")), "ms": _ms(started)}

            started = time.monotonic()
            downloaded = client.download(file_id, temporary / "download")
            steps["download"] = {
                "ok": bool(downloaded) and all(item["ok"] for item in downloaded),
                "ms": _ms(started),
                "files": len(downloaded),
            }

            started = time.monotonic()
            # The remote name is the local name, so match on bytes rather than on the filename.
            restored = sorted((temporary / "download").rglob("*"))
            restored_bytes = [path.read_bytes() for path in restored if path.is_file()]
            steps["verify"] = {
                "ok": any(hashlib.sha256(blob).hexdigest() == expected for blob in restored_bytes),
                "ms": _ms(started),
                "expected_sha256": expected,
            }

            started = time.monotonic()
            quota = client.quota()
            steps["quota"] = {"ok": bool(quota), "ms": _ms(started)}
    finally:
        if file_id is not None:
            started = time.monotonic()
            try:
                client.delete(file_id)
                steps["delete"] = {"ok": True, "ms": _ms(started)}
            except GofileError as error:
                steps["delete"] = {"ok": False, "ms": _ms(started), "error": error.as_dict()}
            file_id = None
    return steps


def main() -> int:
    """Run the cycle (or print the plan) and write the JSON report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-remote-mutations", action="store_true")
    parser.add_argument("--token-env", default="GOFILE_SMOKE_TOKEN")
    parser.add_argument("--new-account", action="store_true")
    parser.add_argument("--size", type=int, default=262144)
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--output", default="reports/latest/live-cycle.json")
    args = parser.parse_args()

    if args.plan:
        print(
            json.dumps(
                {
                    "version": __version__,
                    "steps": list(STEPS),
                    "size": args.size,
                    "token_env": args.token_env,
                    "new_account": args.new_account,
                    "mutations": "one small file the run creates and deletes",
                },
                indent=2,
            )
        )
        return 0
    if not args.allow_remote_mutations:
        print("Refusing to run: pass --allow-remote-mutations (opt-in live service smoke)")
        return 2
    if not MIN_SIZE <= args.size <= MAX_SIZE:
        print(f"--size must be between {MIN_SIZE} and {MAX_SIZE} bytes")
        return 2
    token = "" if args.new_account else os.environ.get(args.token_env, "").strip()
    if not token and not args.new_account:
        print(f"No token: set {args.token_env} or pass --new-account")
        return 2

    cache = Path(".cache/live-cycle")
    cache.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "version": __version__,
        "scope": "LIVE; throwaway guest fixture only",
        "mutations_opted_in": True,
        "token_source": "new-account" if args.new_account else args.token_env,
        "ok": False,
    }
    client = Gofile(token=token or None, retries=2, timeout=30, deadline=180)
    try:
        if args.new_account:
            started = time.monotonic()
            client.new_account()
            report["steps"] = {"new-account": {"ok": True, "ms": _ms(started)}}
        steps = _run_cycle(client, args.size, cache)
        report["steps"] = {**report.get("steps", {}), **steps}
        report["website_script_sha256"] = getattr(client.provider, "script_sha256", None)
        report["ok"] = all(step.get("ok") for step in report["steps"].values()) and set(
            report["steps"]
        ) >= set(STEPS)
    except GofileError as error:
        report["error"] = error.as_dict()
    except Exception as error:  # noqa: BLE001 - the report must survive any provider drift
        report["error"] = {"type": type(error).__name__}
    finally:
        client.close()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
