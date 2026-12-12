#!/usr/bin/env python3
"""Opt-in external smoke test; mutations affect only a fresh owned fixture folder."""

import argparse
import hashlib
import json
import tempfile
import time
from pathlib import Path

from gofile_tool import Gofile, GofileError
from gofile_tool.filesystem.paths import normalize_code


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, help="authorized Gofile file or folder code/URL")
    parser.add_argument("--allow-remote-mutations", action="store_true")
    parser.add_argument("--output", default="reports/latest/live-smoke.json")
    args = parser.parse_args()
    report = {"scope": "LIVE GOFILE", "mutations_opted_in": args.allow_remote_mutations}
    root = Path(".cache/live-smoke")
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as temporary_name:
        tmp = Path(temporary_name)
        client = Gofile(timeout=30, retries=0, deadline=120)
        try:
            meta = client.info(args.target)
            # A folder target has no `size`; record the content type instead of assuming a file.
            report["info"] = {
                "ok": True,
                "name": meta["data"].get("name"),
                "type": meta["data"].get("type"),
                "size": meta["data"].get("size"),
            }
            result = client.download(args.target, tmp / "read-only-target")
            report["download"] = result
            report["website_script_sha256"] = getattr(client.provider, "script_sha256", None)
            if not result or not all(f["ok"] for f in result):
                raise RuntimeError("Download failed")
            file = Path(result[0]["path"])
            digest = hashlib.sha256()
            with file.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            report["download_sha256"] = digest.hexdigest()
        except GofileError as e:
            report["read_error"] = e.as_dict()
        if args.allow_remote_mutations:
            owner = Gofile(retries=0)
            folder = None
            try:
                owner.new_account()  # Isolate fixture mutations from any operator-supplied account.
                if not owner.root:
                    account_id = normalize_code(
                        owner.request("GET", "/accounts/getid")["data"]["id"]
                    )
                    owner.root = owner.request("GET", f"/accounts/{account_id}")["data"][
                        "rootFolder"
                    ]
                owner.root = normalize_code(owner.root)
                folder = owner.request(
                    "POST",
                    "/contents/createFolder",
                    json={
                        "parentFolderId": owner.root,
                        "folderName": "GFT-integration-smoke-fixture",
                        "public": False,
                    },
                )["data"]["id"]
                source = tmp / "roundtrip.txt"
                source.write_text("GFT integration harmless roundtrip fixture.\n")
                up = owner.upload(source, folder_id=folder)
                report["upload"] = {"ok": up["ok"], "size": up["size"]}
                observer = Gofile(retries=0)
                try:
                    observer.info(folder)
                    report["private_gate"] = "UNEXPECTED_ACCESS"
                except GofileError as e:
                    report["private_gate"] = e.code
                report["public"] = owner.set_public(folder)
                read = observer.download(folder, tmp / "public-roundtrip")
                report["public_download"] = read
                report["roundtrip_bytes_match"] = (
                    tmp / "public-roundtrip" / "roundtrip.txt"
                ).read_bytes() == source.read_bytes()
                owner.request(
                    "PUT",
                    f"/contents/{folder}/update",
                    json={"attribute": "password", "attributeValue": "gft-fixture-pass"},
                )
                try:
                    observer.info(folder)
                    report["password_gate"] = "UNEXPECTED_ACCESS"
                except GofileError as e:
                    report["password_gate"] = e.code
                report["password_correct"] = (
                    observer.info(folder, password="gft-fixture-pass")["status"] == "ok"
                )
                owner.request(
                    "PUT",
                    f"/contents/{folder}/update",
                    json={"attribute": "password", "attributeValue": ""},
                )
                # Expire only the folder created by this run; never delete based on a user's URL.
                owner.request(
                    "PUT",
                    f"/contents/{folder}/update",
                    json={
                        "attribute": "expiry",
                        "attributeValue": int(time.time()) - 60,
                        "deleteAfterExpiry": False,
                    },
                )
                try:
                    observer.info(folder)
                    report["expired_gate"] = "UNEXPECTED_ACCESS"
                except GofileError as e:
                    report["expired_gate"] = e.code
                owner.request(
                    "PUT",
                    f"/contents/{folder}/update",
                    json={"attribute": "expiry", "attributeValue": ""},
                )
            except GofileError as e:
                report["mutation_error"] = e.as_dict()
            except Exception as e:
                report["mutation_error"] = {"type": type(e).__name__}
            finally:
                if folder:
                    try:
                        report["cleanup"] = owner.delete(folder)["status"] == "ok"
                    except GofileError as e:
                        report["cleanup_error"] = e.as_dict()
    report["ok"] = not any(k.endswith("_error") for k in report) and report.get("info", {}).get(
        "ok", False
    )
    if args.allow_remote_mutations:
        report["ok"] = (
            report["ok"]
            and report.get("roundtrip_bytes_match", False)
            and report.get("password_correct", False)
            and report.get("cleanup", False)
        )
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
