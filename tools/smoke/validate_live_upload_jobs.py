#!/usr/bin/env python3
"""Live, opt-in upload/resume/download of tiny files in a newly owned folder."""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from gofile_tool import Gofile, GofileError, __version__
from gofile_tool.filesystem.paths import normalize_code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-remote-mutations", action="store_true", required=True)
    parser.add_argument("--output", default="reports/latest/live-upload-job.json")
    args = parser.parse_args()
    report = {"version": __version__, "scope": "LIVE; fresh owned fixture only", "ok": False}
    client = Gofile(retries=0, deadline=180, limit_rate=131072)
    folder = None
    cache = Path(".cache/live-upload-job")
    cache.mkdir(parents=True, exist_ok=True)
    try:
        client.new_account()  # Always mint a fresh account; never operate on user content.
        root = client.root
        if not root:
            account_id = normalize_code(client.request("GET", "/accounts/getid")["data"]["id"])
            root = client.request("GET", f"/accounts/{account_id}")["data"]["rootFolder"]
        root = normalize_code(root)
        folder = client.request(
            "POST",
            "/contents/createFolder",
            json={
                "parentFolderId": root,
                "folderName": "GFT-owned-upload-job-smoke",
                "public": False,
            },
        )["data"]["id"]
        with tempfile.TemporaryDirectory(dir=cache) as temporary_name:
            temporary = Path(temporary_name)
            source = temporary / "source"
            (source / "nested").mkdir(parents=True)
            (source / "empty").mkdir()
            (source / "one.txt").write_text("GFT harmless owned fixture one.\n")
            (source / "nested/two.txt").write_text("GFT harmless owned fixture two.\n")
            job = temporary / "journal"
            first = client.upload_tree(source, folder, job)
            report["upload"] = first
            if first["failed"]:
                raise GofileError("PARTIAL_FAILURE", "Owned fixture upload failed")
            resumed = client.upload_tree(source, folder, job, resume=True)
            report["resume"] = resumed
            report["resume_verified_skip"] = resumed["failed"] == 0 and all(
                f.get("skipped") for f in resumed["files"]
            )
            destination = temporary / "download"
            downloaded = client.download(folder, destination, refresh_links=True)
            report["download"] = downloaded
            expected = {
                p.relative_to(source).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in source.rglob("*")
                if p.is_file()
            }
            actual = {
                p.relative_to(destination).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in destination.rglob("*.txt")
            }
            report["roundtrip_sha256_match"] = expected == actual
            report["ok"] = (
                report["resume_verified_skip"]
                and expected == actual
                and all(f["ok"] for f in downloaded)
            )
    except GofileError as error:
        report["error"] = error.as_dict()
    except Exception as error:
        report["error"] = {"type": type(error).__name__}
    finally:
        if folder:
            try:
                report["cleanup"] = client.delete(folder)["status"] == "ok"
            except GofileError as error:
                report["cleanup_error"] = error.as_dict()
        report["ok"] = report["ok"] and report.get("cleanup", False)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
