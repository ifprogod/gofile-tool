"""S3 multipart upload: create, complete, and abort."""

import secrets
import shutil
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, normalize_code
from gofile_tool.gateways.http_errors import SPOOL_CHUNK_BYTES, guard
from gofile_tool.gateways.xml_codec import extract_xml_tags, xml_esc
from gofile_tool.transfers.pack import _can_stream_directly, _upload_raw_file

from .handler import _S3HandlerBase
from .objects import _ensure_s3_folder_chain, _find_s3_key


class _S3MultipartMixin(_S3HandlerBase):
    """`do_POST` for multipart create and complete."""

    @guard
    def do_POST(self) -> None:
        """Start a multipart upload or complete one from its part list."""
        if not self._authorized():
            self._s3_error(403, "AccessDenied", "Invalid S3 credentials")
            return
        bkt, key, qs = self._parse_route()
        if bkt != self.ctx.bucket or not key:
            self._s3_error(404, "NoSuchBucket", "Target bucket/key invalid")
            return
        if "uploads" in qs:
            up_id = secrets.token_hex(12)
            with self.ctx.lock:
                self.ctx.staging[up_id] = {"key": key, "parts": {}}
            self._xml_reply(
                200,
                "<InitiateMultipartUploadResult>"
                f"<Bucket>{xml_esc(self.ctx.bucket)}</Bucket>"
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
                    "A valid Content-Length header is required; chunked bodies are not supported",
                )
                return
            body = self.rfile.read(clen) if clen > 0 else b""
            try:
                part_nums = [int(t) for t in extract_xml_tags(body, "PartNumber")]
            except ValueError:
                self._s3_error(400, "InvalidPart", "Malformed PartNumber")
                return
            etags = [t.strip().strip('"') for t in extract_xml_tags(body, "ETag")]
            with self.ctx.lock:
                session = self.ctx.staging.pop(up_id, None)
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
        assembled = self.ctx.spool_root / f"{up_id}.assembled"
        with open(assembled, "wb") as out_fh:
            for pn in ordered:
                with open(parts[pn][1], "rb") as part_fh:
                    shutil.copyfileobj(part_fh, out_fh, SPOOL_CHUNK_BYTES)
        try:
            end = self.ctx.deadline(600)
            existing = _find_s3_key(self.ctx.client, self.ctx.root_id, key, end)
            segs = [s for s in key.strip("/").split("/") if s]
            parent_id = _ensure_s3_folder_chain(self.ctx.client, self.ctx.root_id, segs[:-1], end)
            res = _upload_raw_file(
                self.ctx.client,
                assembled,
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
            self._xml_reply(
                200,
                "<CompleteMultipartUploadResult>"
                f"<Bucket>{xml_esc(self.ctx.bucket)}</Bucket>"
                f"<Key>{xml_esc(key)}</Key>"
                f"<ETag>&quot;{xml_esc(res['md5'])}&quot;</ETag>"
                "</CompleteMultipartUploadResult>",
            )
        finally:
            assembled.unlink()
