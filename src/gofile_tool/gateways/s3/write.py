"""Object-mutating S3 verbs: `PutObject`, `UploadPart`, and `DeleteObject`."""

import secrets
from pathlib import Path
from typing import Any, cast

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, normalize_code
from gofile_tool.gateways.http_errors import guard
from gofile_tool.transfers.pack import _can_stream_directly, _upload_raw_file

from .handler import _S3HandlerBase
from .objects import _ensure_s3_folder_chain, _file_md5, _find_s3_key

MAX_S3_OBJECT_BYTES = 512 * 1024 * 1024


class _S3WriteMixin(_S3HandlerBase):
    """`do_PUT` and `do_DELETE` for the S3 gateway handler."""

    @guard
    def do_PUT(self) -> None:
        """Store one object or upload one part of a multipart upload."""
        if not self._authorized():
            self._s3_error(403, "AccessDenied", "Invalid S3 credentials")
            return
        bkt, key, qs = self._parse_route()
        if bkt != self.ctx.bucket or not key:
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
            with self.ctx.lock:
                session = self.ctx.staging.get(up_id)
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
            with self.ctx.lock:
                cast(dict[str, Any], session)["parts"][pnum] = (etag_hex, part_path)
            self.send_response(200)
            self.send_header("ETag", f'"{etag_hex}"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        body_path = self._spool_body(clen, f"{secrets.token_hex(8)}.body")
        if body_path is None:
            self._s3_error(400, "IncompleteBody", "Request body ended before Content-Length bytes")
            return
        try:
            self._commit_object(key, body_path)
        finally:
            body_path.unlink()

    def _commit_object(self, key: str, src: Path) -> str:
        end = self.ctx.deadline(600)
        existing = _find_s3_key(self.ctx.client, self.ctx.root_id, key, end)
        segs = [s for s in key.strip("/").split("/") if s]
        parent_id = _ensure_s3_folder_chain(self.ctx.client, self.ctx.root_id, segs[:-1], end)
        res = _upload_raw_file(
            self.ctx.client,
            src,
            component(segs[-1]),
            parent_id,
            end,
            _can_stream_directly(self.ctx.client),
        )
        if existing is not None:
            old_id = normalize_code(str(existing["id"]))
            try:
                self.ctx.client.delete([old_id])
            except (GofileError, OSError) as exc:
                reason = exc.code if isinstance(exc, GofileError) else "FILESYSTEM_ERROR"
                raise GofileError(
                    "PARTIAL_FAILURE",
                    "Replacement object "
                    + str(res.get("file_id", "unknown"))
                    + " was uploaded, but deletion of prior object "
                    + old_id
                    + " was not confirmed ("
                    + reason
                    + "); inspect the key for duplicate versions.",
                ) from None
        etag_hex = str(res["md5"])
        self.send_response(200)
        self.send_header("ETag", f'"{etag_hex}"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return etag_hex

    @guard
    def do_DELETE(self) -> None:
        """Abort a multipart upload or delete one object."""
        if not self._authorized():
            self._s3_error(403, "AccessDenied", "Invalid S3 credentials")
            return
        bkt, key, qs = self._parse_route()
        if bkt != self.ctx.bucket or not key:
            self._s3_error(404, "NoSuchBucket", "Target bucket/key invalid")
            return
        if "uploadId" in qs:
            with self.ctx.lock:
                session = self.ctx.staging.pop(qs["uploadId"][0], None)
            if session is not None:
                for _etag, part_path in session["parts"].values():
                    part_path.unlink()
            self.send_response(204)
            self.end_headers()
            return
        end = self.ctx.deadline(300)
        obj = _find_s3_key(self.ctx.client, self.ctx.root_id, key, end)
        if obj is not None:
            self.ctx.client.delete([normalize_code(str(obj["id"]))])
        self.send_response(204)
        self.end_headers()
