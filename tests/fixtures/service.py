"""In-memory Gofile-like HTTP service, range store, and mutation recorder.

Only test code installs these endpoints into the client: production has no `--insecure-endpoint`
switch and never sends a real Gofile token to this server.
"""

import hashlib
import json
import math
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional, TypedDict
from urllib.parse import parse_qs, urlsplit

BODY = b"fixture-content\n" * 8192


class ServiceState(TypedDict):
    calls: list[tuple[str, str, dict[str, str]]]
    files: dict[str, bytes]
    uploads: list[str]
    created_folders: dict[str, dict[str, object]]
    deleted: list[str]
    published: list[tuple[str, dict[str, object]]]
    failures: dict[str, int]


@contextmanager
def service() -> Iterator[tuple[str, ServiceState]]:
    state: ServiceState = {
        "calls": [],
        "files": {},
        "uploads": [],
        "created_folders": {},
        "deleted": [],
        "published": [],
        "failures": {},
    }

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            pass

        def respond(
            self, payload: object, status: int = 200, headers: Optional[Mapping[str, str]] = None
        ) -> None:
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def record(self) -> str:
            path = urlsplit(self.path).path
            state["calls"].append((self.command, self.path, dict(self.headers)))
            return path

        def file(self, fid: str, **extra: object) -> dict[str, object]:
            data = state["files"].get(fid, BODY)
            return dict(
                id=fid,
                type="file",
                name=fid + ".bin",
                size=len(data),
                md5=hashlib.md5(data).hexdigest(),
                link=base + "/store/" + fid,
                canAccess=True,
                **extra,
            )

        def do_GET(self) -> None:
            path = self.record()
            q = parse_qs(urlsplit(self.path).query)
            if path == "/accounts/website":
                return self.respond({"status": "ok", "data": {"rootFolder": "root"}})
            if path.startswith("/contents/"):
                fid = path.split("/")[-1]
                if fid == "upload-root" or fid in state["created_folders"]:
                    return self.respond(
                        {
                            "status": "ok",
                            "data": {
                                "id": fid,
                                "type": "folder",
                                "children": {},
                                "canAccess": True,
                            },
                        }
                    )
                if fid == "retry":
                    n = state["failures"].get("retry", 0)
                    state["failures"]["retry"] = n + 1
                    if n < 2:
                        return self.respond(
                            {"status": "error-rateLimit"}, 429, {"Retry-After": "0"}
                        )
                if (
                    fid == "premium"
                    and self.headers.get("Authorization") != "Bearer premium-test-token"
                ):
                    return self.respond({"status": "error-notPremium"})
                if fid == "not-premium-401":
                    return self.respond({"status": "error-notPremium"}, 401)
                if (
                    fid == "signature"
                    and self.headers.get("X-Website-Token") != "fixture-signature"
                ):
                    return self.respond({"status": "error-notPremium"}, 401)
                if fid == "private":
                    return self.respond(
                        {"status": "ok", "data": {"canAccess": False, "public": False}}
                    )
                if fid == "expired":
                    return self.respond({"status": "ok", "data": {"canAccess": False, "expire": 1}})
                if fid == "password" and q.get("password") != [
                    hashlib.sha256(b"correct password").hexdigest()
                ]:
                    return self.respond(
                        {
                            "status": "ok",
                            "data": {
                                "canAccess": False,
                                "password": True,
                                "passwordStatus": "passwordWrong",
                            },
                        }
                    )
                if fid == "missing":
                    return self.respond({"status": "error-notFound"}, 404)
                if fid == "malformed":
                    return self.respond({"status": "ok", "data": []})
                if fid == "slow":
                    time.sleep(2)
                if fid == "root":
                    count = int(q.get("pageSize", ["100"])[0])
                    page = int(q.get("page", ["1"])[0])
                    total = 205
                    children = {
                        str(i): self.file("f" + str(i))
                        for i in range((page - 1) * count, min(total, page * count))
                    }
                    return self.respond(
                        {
                            "status": "ok",
                            "data": {
                                "type": "folder",
                                "children": children,
                                "childrenCount": total,
                            },
                            "metadata": {
                                "totalPages": math.ceil(total / count),
                                "totalCount": total,
                                "hasNextPage": page * count < total,
                            },
                        }
                    )
                if fid == "small-folder":
                    children = {str(i): self.file("s" + str(i)) for i in range(8)}
                    return self.respond(
                        {
                            "status": "ok",
                            "data": {"type": "folder", "children": children, "childrenCount": 8},
                        }
                    )
                return self.respond(
                    {
                        "status": "ok",
                        "data": self.file(fid, **({"isFrozen": True} if fid == "frozen" else {})),
                    }
                )
            if path.startswith("/store/"):
                fid = path.split("/")[-1]
                body = state["files"].get(fid, BODY)
                total = len(body)
                start = 0
                status = 200
                if "Range" in self.headers and fid != "ignore-range":
                    start = int(self.headers["Range"].split("=")[1].split("-")[0])
                    status = 206
                    if start >= total:
                        return self.respond({}, 416)
                self.send_response(status)
                self.send_header("Content-Length", str(total - start))
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{total - 1}/{total}")
                self.end_headers()
                try:
                    self.wfile.write(body[start:])
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return
            return self.respond({"status": "error-notFound"}, 404)

        def do_POST(self) -> None:
            path = self.record()
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if path == "/accounts":
                return self.respond(
                    {"status": "ok", "data": {"token": "guest-test-token", "rootFolder": "root"}}
                )
            if path == "/contents/createFolder":
                value = json.loads(raw)
                fid = "folder" + str(len(state["created_folders"]))
                state["created_folders"][fid] = value
                return self.respond({"status": "ok", "data": {"id": fid}})
            if path == "/uploadfile":
                message = BytesParser(policy=default).parsebytes(
                    (
                        "Content-Type: "
                        + self.headers["Content-Type"]
                        + "\r\nMIME-Version: 1.0\r\n\r\n"
                    ).encode()
                    + raw
                )
                part = next(
                    p
                    for p in message.iter_parts()
                    if p.get_param("name", header="content-disposition") == "file"
                )
                body = part.get_payload(decode=True)
                if not isinstance(body, bytes):
                    raise ValueError("Multipart fixture file did not contain bytes")
                fid = "uploaded" + str(len(state["uploads"]))
                state["files"][fid] = body
                state["uploads"].append(fid)
                return self.respond(
                    {
                        "status": "ok",
                        "data": {
                            "id": fid,
                            "name": part.get_filename(),
                            "size": len(body),
                            "md5": hashlib.md5(body).hexdigest(),
                            "code": fid,
                        },
                    }
                )
            return self.respond({"status": "error-notFound"}, 404)

        def do_PUT(self) -> None:
            path = self.record()
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            state["published"].append((path, json.loads(raw)))
            return self.respond({"status": "ok", "data": {}})

        def do_DELETE(self) -> None:
            self.record()
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            ids = data["contentsId"].split(",")
            state["deleted"].extend(ids)
            return self.respond(
                {"status": "ok", "data": {i: {"status": "ok", "data": {}} for i in ids}}
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    base = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield base, state
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
