#!/usr/bin/env python3
"""Explicitly validate basic owner management using a new guest and tiny fixture.

Never supply an existing user token. This harness creates its own account and
only deletes the folder it created, even when a later operation fails.
"""

import argparse
import json
import tempfile
from pathlib import Path

from gofile_tool import Gofile, GofileError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-remote-mutations", action="store_true", required=True)
    parser.add_argument("--output", default="reports/latest/live-management.json")
    args = parser.parse_args()
    owner = Gofile(retries=0, deadline=120)
    report: dict[str, object] = {"scope": "LIVE owned guest fixture; no paid features claimed"}
    folder = None
    try:
        owner.new_account()
        account = owner.manage("account")
        report["account"] = account["status"]
        root = account["data"]["rootFolder"]
        folder = owner.manage("mkdir", root, value="gft-rc3-fixture")["data"]["id"]
        report["mkdir"] = True
        report["rename"] = owner.manage("rename", folder, value="gft-rc3-renamed")["status"]
        report["set_description"] = owner.manage(
            "set", folder, attribute="description", value="Temporary GFT management smoke test"
        )["status"]
        cache = Path(".cache/management-smoke")
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as temporary:
            file = Path(temporary) / "fixture.txt"
            file.write_text("GFT rc3 safe fixture.\n")
            uploaded = owner.upload(file, folder_id=folder)
            nested = owner.manage("mkdir", folder, value="nested")["data"]["id"]
            try:
                report["move"] = owner.manage("move", uploaded["file_id"], destination=nested)[
                    "status"
                ]
            except GofileError as error:
                if error.api_status != "error-notPremium":
                    raise
                # `PUT /contents/move` is Premium-gated on gofile.io: a guest cannot move
                # content.  Record the tier limitation and keep validating the fixture.
                report["move"] = "premium_required"
                report["move_api_status"] = error.api_status
            report["walk_count"] = len(owner.walk(folder))
            result = owner.download(
                folder, Path(temporary) / "download", dry_run=True, include="*.txt"
            )
            report["dry_run"] = bool(result and result[0]["planned"])
        report["ok"] = True
    except GofileError as error:
        report["error"] = error.as_dict()
        report["ok"] = False
    finally:
        if folder:
            try:
                report["cleanup"] = owner.delete(folder)["status"]
            except GofileError as error:
                report["cleanup_error"] = error.as_dict()
                report["ok"] = False
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
