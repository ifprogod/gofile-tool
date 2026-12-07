"""S3-compatible local gateway over an owned Gofile folder (`gft serve s3`).

Supports `ListBuckets`, `ListObjectsV2`, `HeadObject`, `GetObject` (with `Range`),
`PutObject`, `DeleteObject`, and S3 Multipart Upload (`CreateMultipartUpload`,
`UploadPart`, `CompleteMultipartUpload`, `AbortMultipartUpload`) for Restic, Kopia,
Litestream, DVC, and `aws --endpoint-url` workflows.
"""

import hashlib
import hmac
import secrets
import shutil
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator, Optional, cast
from urllib.parse import parse_qs, quote, unquote, urlsplit

from gofile_tool.filesystem.paths import component, normalize_code
from gofile_tool.gateways.http_errors import (
    SPOOL_CHUNK_BYTES,
    GuardedHandler,
    declared_length,
    guard,
    spool_body,
)
from gofile_tool.gateways.range_util import iter_remote_slices, parse_http_range
from gofile_tool.gateways.xml_mini import extract_xml_tags, xml_esc
from gofile_tool.transfers.pack import _can_stream_directly, _upload_raw_file

MAX_S3_OBJECT_BYTES = 512 * 1024 * 1024
SIGV4_SCHEME = "AWS4-HMAC-SHA256"


def _verify_sigv4(headers: Any, method: str, path: str, access_key: str, secret_key: str) -> bool:
    """Return True when the request carries a valid AWS SigV4 signature for `access_key`."""
    scheme, _, rest = str(headers.get("Authorization", "")).partition(" ")
    if scheme != SIGV4_SCHEME:
        return False
    fields = dict(part.strip().split("=", 1) for part in rest.split(",") if "=" in part)
    cred = fields.get("Credential", "").split("/")
    signed = fields.get("SignedHeaders", "")
    signature = fields.get("Signature", "")
    amz_date = str(headers.get("x-amz-date", ""))
    payload_hash = str(headers.get("x-amz-content-sha256", ""))
    if len(cred) != 5 or cred[0] != access_key or cred[4] != "aws4_request":
        return False
    datestamp, region, service = cred[1], cred[2], cred[3]
    if not signed or len(signature) != 64 or not amz_date.startswith(datestamp):
        return False
    if not payload_hash:
        return False
    names = [n.strip().lower() for n in signed.split(";") if n.strip()]
    canonical_headers = "".join(f"{n}:{str(headers.get(n, '')).strip()}\n" for n in names)
    parsed = urlsplit(path)
    pairs = sorted(
        f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}"
        for k, vals in parse_qs(parsed.query, keep_blank_values=True).items()
        for v in vals
    )
    canonical_request = "\n".join(
        [
            method,
            parsed.path,
            "&".join(pairs),
            canonical_headers,
            ";".join(names),
            payload_hash,
        ]
    )
    scope = f"{datestamp}/{region}/{service}/aws4_request"
    to_sign = "\n".join(
        [
            SIGV4_SCHEME,
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    key = hmac.new(
        ("AWS4" + secret_key).encode("utf-8"), datestamp.encode("utf-8"), hashlib.sha256
    ).digest()
    for part in (region, service, "aws4_request"):
        key = hmac.new(key, part.encode("utf-8"), hashlib.sha256).digest()
    expected = hmac.new(key, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def _iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _file_md5(path: Path) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(SPOOL_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ensure_s3_folder_chain(client: Any, root_id: str, dir_parts: list[str], end: float) -> str:
    cur_id = root_id
    for seg in dir_parts:
        want = component(seg)
        data = client.info(cur_id, page=1, page_size=1000, _end=end)["data"]
        children = data.get("children") or {}
        vals = children.values() if isinstance(children, dict) else children
        sub_id: Optional[str] = None
        for ch in vals:
            if ch.get("type") == "folder" and component(ch.get("name")) == want:
                sub_id = normalize_code(str(ch["id"]))
                break
        if sub_id is None:
            created = client.manage("mkdir", cur_id, value=want)["data"]
            sub_id = normalize_code(str(created["id"]))
        cur_id = sub_id
    return cur_id


def _find_s3_key(client: Any, root_id: str, key: str, end: float) -> Optional[dict[str, Any]]:
    segs = [s for s in key.strip("/").split("/") if s]
    if not segs:
        return None
    cur_id = root_id
    for seg in segs[:-1]:
        want = component(seg)
        data = client.info(cur_id, page=1, page_size=1000, _end=end)["data"]
        children = data.get("children") or {}
        vals = children.values() if isinstance(children, dict) else children
        nxt: Optional[str] = None
        for ch in vals:
            if ch.get("type") == "folder" and component(ch.get("name")) == want:
                nxt = normalize_code(str(ch["id"]))
                break
        if nxt is None:
            return None
        cur_id = nxt
    leaf = component(segs[-1])
    data = client.info(cur_id, page=1, page_size=1000, _end=end)["data"]
    children = data.get("children") or {}
    vals = children.values() if isinstance(children, dict) else children
    for ch in vals:
        if ch.get("type") == "file" and component(ch.get("name")) == leaf:
            return dict(ch)
    return None


def create_s3_gateway(
    client: Any,
    root_folder_id: str,
    *,
    bucket_name: str = "gofile",
    host: str = "127.0.0.1",
    port: int = 0,
    access_key: Optional[str] = None,
    secret_key: Optional[str] = None,
) -> ThreadingHTTPServer:
    """Create a local S3-compatible gateway mapping `bucket_name` onto `root_folder_id`.

    With `secret_key` set, AWS SigV4 signatures are verified; without it only
    `Bearer <access_key>` is accepted and an unsigned SigV4 header is never trusted.
    """
    client.require_owner()
    norm_root = normalize_code(root_folder_id)
    mp_lock = threading.Lock()
    multipart_staging: dict[str, dict[str, Any]] = {}
    spool_root = Path(tempfile.mkdtemp(prefix="gft-s3-"))

    class S3Handler(GuardedHandler):
        def log_message(self, format: str, *args: object) -> None:
            return None

        def _fail_response(self, status: int, message: str) -> None:
            code = {400: "InvalidArgument", 502: "BadGateway", 503: "SlowDown"}.get(
                status, "InternalError"
            )
            self._s3_error(status, code, message)

        def _authorized(self) -> bool:
            if not access_key:
                return True
            hdr = self.headers.get("Authorization", "")
            if hdr.startswith("Bearer "):
                expected = access_key if not secret_key else f"{access_key}:{secret_key}"
                return hmac.compare_digest(
                    hdr[7:].strip().encode("utf-8"), expected.encode("utf-8")
                )
            if not secret_key:
                return False
            return _verify_sigv4(self.headers, self.command, self.path, access_key, secret_key)

        def _declared_length(self) -> Optional[int]:
            """Return the declared body length, or None when missing, chunked or invalid."""
            return declared_length(self.headers)

        def _spool_body(self, clen: int, name: str) -> Optional[Path]:
            """Stream the request body into a file under the gateway spool directory."""
            path = spool_root / name
            return path if spool_body(self.rfile, path, clen) else None

        def _xml_reply(self, status: int, xml_str: str) -> None:
            raw = ('<?xml version="1.0" encoding="UTF-8"?>' + xml_str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/xml")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _s3_error(self, status: int, code_str: str, message: str) -> None:
            self._xml_reply(
                status,
                f"<Error><Code>{xml_esc(code_str)}</Code><Message>{xml_esc(message)}</Message></Error>",
            )

        def _parse_route(self) -> tuple[str, str, dict[str, list[str]]]:
            parsed = urlsplit(self.path)
            raw_path = unquote(parsed.path).lstrip("/")
            qs = parse_qs(parsed.query, keep_blank_values=True)
            if not raw_path:
                return "", "", qs
            if "/" not in raw_path:
                return raw_path, "", qs
            bkt, key = raw_path.split("/", 1)
            return bkt, key, qs

        @guard
        def do_HEAD(self) -> None:
            if not self._authorized():
                self.send_response(403)
                self.end_headers()
                return
            bkt, key, _ = self._parse_route()
            if bkt != bucket_name or not key:
                self.send_response(404)
                self.end_headers()
                return
            end = time.monotonic() + float(getattr(client, "deadline", 300))
            obj = _find_s3_key(client, norm_root, key, end)
            if obj is None:
                self.send_response(404)
                self.end_headers()
                return
            etag = f'"{obj.get("md5") or "0"}"'
            self.send_response(200)
            self.send_header("Content-Length", str(int(obj.get("size") or 0)))
            self.send_header("ETag", etag)
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()

        @guard
        def do_GET(self) -> None:
            if not self._authorized():
                self._s3_error(403, "AccessDenied", "Invalid S3 credentials")
                return
            bkt, key, qs = self._parse_route()
            end = time.monotonic() + float(getattr(client, "deadline", 300))
            if not bkt:
                self._xml_reply(
                    200,
                    '<ListAllMyBucketsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                    "<Buckets><Bucket>"
                    f"<Name>{xml_esc(bucket_name)}</Name>"
                    f"<CreationDate>{_iso_utc(0)}</CreationDate>"
                    "</Bucket></Buckets></ListAllMyBucketsResult>",
                )
                return
            if bkt != bucket_name:
                self._s3_error(404, "NoSuchBucket", f"Bucket {bkt} does not exist")
                return
            if not key:
                prefix = (qs.get("prefix") or [""])[0]
                files = client.walk(norm_root, _end=end)
                contents_xml: list[str] = []
                for f in files:
                    rel_parts = [*f.get("_parts", []), f["name"]]
                    fkey = "/".join(rel_parts)
                    if prefix and not fkey.startswith(prefix):
                        continue
                    sz = int(f.get("size") or 0)
                    md5 = str(f.get("md5") or "")
                    ts = float(f.get("createTime") or 0)
                    contents_xml.append(
                        "<Contents>"
                        f"<Key>{xml_esc(fkey)}</Key>"
                        f"<LastModified>{_iso_utc(ts)}</LastModified>"
                        f"<ETag>&quot;{xml_esc(md5)}&quot;</ETag>"
                        f"<Size>{sz}</Size>"
                        "<StorageClass>STANDARD</StorageClass>"
                        "</Contents>"
                    )
                self._xml_reply(
                    200,
                    '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                    f"<Name>{xml_esc(bucket_name)}</Name>"
                    f"<Prefix>{xml_esc(prefix)}</Prefix>"
                    f"<KeyCount>{len(contents_xml)}</KeyCount>"
                    "<IsTruncated>false</IsTruncated>"
                    + "".join(contents_xml)
                    + "</ListBucketResult>",
                )
                return

            obj = _find_s3_key(client, norm_root, key, end)
            if obj is None:
                self._s3_error(404, "NoSuchKey", f"Key {key} not found")
                return
            size = int(obj.get("size") or 0)
            link = str(obj.get("link") or "")
            etag = f'"{obj.get("md5") or ""}"'
            rng_hdr = self.headers.get("Range")
            if rng_hdr:
                try:
                    lo, hi = cast(tuple[int, int], parse_http_range(rng_hdr, size))
                except ValueError:
                    self._s3_error(416, "InvalidRange", "Requested range not satisfiable")
                    return
                cnt = hi - lo + 1
                # The first window is fetched before the status line so a store failure is
                # reported as 502/503; the remaining windows are relayed as they arrive.
                stream: Iterator[bytes] = iter_remote_slices(client, link, lo, cnt)
                first = next(stream, b"")
                self.send_response(206)
                self.send_header("ETag", etag)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {lo}-{hi}/{size}")
                self.send_header("Content-Length", str(cnt))
                self.end_headers()
                self.wfile.write(first)
                for chunk in stream:
                    self.wfile.write(chunk)
                return

            stream = iter_remote_slices(client, link, 0, size) if size > 0 else iter(())
            first = next(stream, b"")
            self.send_response(200)
            self.send_header("ETag", etag)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            self.wfile.write(first)
            for chunk in stream:
                self.wfile.write(chunk)

        @guard
        def do_PUT(self) -> None:
            if not self._authorized():
                self._s3_error(403, "AccessDenied", "Invalid S3 credentials")
                return
            bkt, key, qs = self._parse_route()
            if bkt != bucket_name or not key:
                self._s3_error(404, "NoSuchBucket", "Target bucket/key invalid")
                return
            clen = self._declared_length()
            if clen is None:
                self._s3_error(
                    411,
                    "MissingContentLength",
                    "A valid Content-Length header is required; chunked bodies are not supported",
                )
                return
            if clen > MAX_S3_OBJECT_BYTES:
                self._s3_error(413, "EntityTooLarge", "Payload exceeds gateway limit")
                return

            if "uploadId" in qs and "partNumber" in qs:
                up_id = qs["uploadId"][0]
                try:
                    pnum = int(qs["partNumber"][0])
                except ValueError:
                    self._s3_error(400, "InvalidArgument", "Malformed partNumber")
                    return
                with mp_lock:
                    session = multipart_staging.get(up_id)
                    known = session is not None and session["key"] == key
                if not known:
                    self._s3_error(404, "NoSuchUpload", "Unknown uploadId")
                    return
                part_path = self._spool_body(clen, f"{up_id}-{pnum}.part")
                if part_path is None:
                    self._s3_error(
                        400, "IncompleteBody", "Request body ended before Content-Length bytes"
                    )
                    return
                etag_hex = _file_md5(part_path)
                with mp_lock:
                    cast(dict[str, Any], session)["parts"][pnum] = (etag_hex, part_path)
                self.send_response(200)
                self.send_header("ETag", f'"{etag_hex}"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            body_path = self._spool_body(clen, f"{secrets.token_hex(8)}.body")
            if body_path is None:
                self._s3_error(
                    400, "IncompleteBody", "Request body ended before Content-Length bytes"
                )
                return
            try:
                self._commit_object(key, body_path)
            finally:
                body_path.unlink()

        def _commit_object(self, key: str, src: Path) -> str:
            end = time.monotonic() + float(getattr(client, "deadline", 600))
            existing = _find_s3_key(client, norm_root, key, end)
            if existing is not None:
                client.delete([normalize_code(str(existing["id"]))])
            segs = [s for s in key.strip("/").split("/") if s]
            parent_id = _ensure_s3_folder_chain(client, norm_root, segs[:-1], end)
            res = _upload_raw_file(
                client,
                src,
                component(segs[-1]),
                parent_id,
                end,
                _can_stream_directly(client),
            )
            etag_hex = str(res["md5"])
            self.send_response(200)
            self.send_header("ETag", f'"{etag_hex}"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return etag_hex

        @guard
        def do_POST(self) -> None:
            if not self._authorized():
                self._s3_error(403, "AccessDenied", "Invalid S3 credentials")
                return
            bkt, key, qs = self._parse_route()
            if bkt != bucket_name or not key:
                self._s3_error(404, "NoSuchBucket", "Target bucket/key invalid")
                return
            if "uploads" in qs:
                up_id = secrets.token_hex(12)
                with mp_lock:
                    multipart_staging[up_id] = {"key": key, "parts": {}}
                self._xml_reply(
                    200,
                    "<InitiateMultipartUploadResult>"
                    f"<Bucket>{xml_esc(bucket_name)}</Bucket>"
                    f"<Key>{xml_esc(key)}</Key>"
                    f"<UploadId>{up_id}</UploadId>"
                    "</InitiateMultipartUploadResult>",
                )
                return
            if "uploadId" in qs:
                up_id = qs["uploadId"][0]
                clen = self._declared_length()
                if clen is None:
                    self._s3_error(
                        411,
                        "MissingContentLength",
                        "A valid Content-Length header is required; "
                        "chunked bodies are not supported",
                    )
                    return
                body = self.rfile.read(clen) if clen > 0 else b""
                try:
                    part_nums = [int(t) for t in extract_xml_tags(body, "PartNumber")]
                except ValueError:
                    self._s3_error(400, "InvalidPart", "Malformed PartNumber")
                    return
                etags = [t.strip().strip('"') for t in extract_xml_tags(body, "ETag")]
                with mp_lock:
                    session = multipart_staging.pop(up_id, None)
                if session is None:
                    self._s3_error(404, "NoSuchUpload", "Unknown uploadId")
                    return
                try:
                    if session["key"] != key:
                        self._s3_error(404, "NoSuchUpload", "Unknown uploadId")
                        return
                    self._complete_multipart(key, up_id, session, part_nums, etags)
                finally:
                    for _etag, part_path in session["parts"].values():
                        part_path.unlink()
                return
            self._s3_error(400, "InvalidRequest", "Unsupported POST query")

        def _complete_multipart(
            self,
            key: str,
            up_id: str,
            session: dict[str, Any],
            part_nums: list[int],
            etags: list[str],
        ) -> None:
            parts: dict[int, tuple[str, Path]] = session["parts"]
            ordered = part_nums if part_nums else sorted(parts)
            if ordered != sorted(ordered) or len(set(ordered)) != len(ordered):
                self._s3_error(
                    400, "InvalidPartOrder", "Multipart parts must be listed in ascending order"
                )
                return
            if etags and len(etags) != len(ordered):
                self._s3_error(400, "InvalidPart", "Each listed part must include its ETag")
                return
            for idx, pn in enumerate(ordered):
                if pn not in parts:
                    self._s3_error(400, "InvalidPart", f"Missing multipart part {pn}")
                    return
                if etags and etags[idx] != parts[pn][0]:
                    self._s3_error(400, "InvalidPart", f"ETag mismatch for part {pn}")
                    return
            assembled = spool_root / f"{up_id}.assembled"
            with open(assembled, "wb") as out_fh:
                for pn in ordered:
                    with open(parts[pn][1], "rb") as part_fh:
                        shutil.copyfileobj(part_fh, out_fh, SPOOL_CHUNK_BYTES)
            try:
                end = time.monotonic() + float(getattr(client, "deadline", 600))
                existing = _find_s3_key(client, norm_root, key, end)
                if existing is not None:
                    client.delete([normalize_code(str(existing["id"]))])
                segs = [s for s in key.strip("/").split("/") if s]
                parent_id = _ensure_s3_folder_chain(client, norm_root, segs[:-1], end)
                res = _upload_raw_file(
                    client,
                    assembled,
                    component(segs[-1]),
                    parent_id,
                    end,
                    _can_stream_directly(client),
                )
                self._xml_reply(
                    200,
                    "<CompleteMultipartUploadResult>"
                    f"<Bucket>{xml_esc(bucket_name)}</Bucket>"
                    f"<Key>{xml_esc(key)}</Key>"
                    f"<ETag>&quot;{xml_esc(res['md5'])}&quot;</ETag>"
                    "</CompleteMultipartUploadResult>",
                )
            finally:
                assembled.unlink()

        @guard
        def do_DELETE(self) -> None:
            if not self._authorized():
                self._s3_error(403, "AccessDenied", "Invalid S3 credentials")
                return
            bkt, key, qs = self._parse_route()
            if bkt != bucket_name or not key:
                self._s3_error(404, "NoSuchBucket", "Target bucket/key invalid")
                return
            if "uploadId" in qs:
                with mp_lock:
                    session = multipart_staging.pop(qs["uploadId"][0], None)
                if session is not None:
                    for _etag, part_path in session["parts"].values():
                        part_path.unlink()
                self.send_response(204)
                self.end_headers()
                return
            end = time.monotonic() + float(getattr(client, "deadline", 300))
            obj = _find_s3_key(client, norm_root, key, end)
            if obj is not None:
                client.delete([normalize_code(str(obj["id"]))])
            self.send_response(204)
            self.end_headers()

    class _S3Server(ThreadingHTTPServer):
        def server_close(self) -> None:
            super().server_close()
            shutil.rmtree(spool_root, ignore_errors=True)

    return _S3Server((host, port), S3Handler)
