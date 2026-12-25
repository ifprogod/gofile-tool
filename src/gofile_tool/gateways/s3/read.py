"""Read-only S3 verbs: `HeadObject` and `GetObject`, including `Range`."""

from collections.abc import Iterator
from typing import cast

from gofile_tool.gateways.http_errors import guard
from gofile_tool.gateways.http_ranges import iter_remote_slices, parse_http_range
from gofile_tool.gateways.xml_codec import xml_esc

from .auth import _iso_utc
from .handler import _S3HandlerBase
from .objects import _find_s3_key


class _S3ReadMixin(_S3HandlerBase):
    """`do_HEAD` and `do_GET` for the S3 gateway handler."""

    @guard
    def do_HEAD(self) -> None:
        """Return the size, ETag, and range support of one object."""
        if not self._authorized():
            self.send_response(403)
            self.end_headers()
            return
        bkt, key, _ = self._parse_route()
        if bkt != self.ctx.bucket or not key:
            self.send_response(404)
            self.end_headers()
            return
        end = self.ctx.deadline(300)
        obj = _find_s3_key(self.ctx.client, self.ctx.root_id, key, end)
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
        """List the bucket or return one object, honoring `Range`."""
        if not self._authorized():
            self._s3_error(403, "AccessDenied", "Invalid S3 credentials")
            return
        bkt, key, qs = self._parse_route()
        end = self.ctx.deadline(300)
        if not bkt:
            self._xml_reply(
                200,
                '<ListAllMyBucketsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                "<Buckets><Bucket>"
                f"<Name>{xml_esc(self.ctx.bucket)}</Name>"
                f"<CreationDate>{_iso_utc(0)}</CreationDate>"
                "</Bucket></Buckets></ListAllMyBucketsResult>",
            )
            return
        if bkt != self.ctx.bucket:
            self._s3_error(404, "NoSuchBucket", f"Bucket {bkt} does not exist")
            return
        if not key:
            self._list_bucket(qs, end)
            return

        self._serve_object(key, end)

    def _list_bucket(self, qs: dict[str, list[str]], end: float) -> None:
        """Reply with the (optionally prefix-filtered) bucket listing XML."""
        prefix = (qs.get("prefix") or [""])[0]
        files = self.ctx.client.walk(self.ctx.root_id, _end=end)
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
            f"<Name>{xml_esc(self.ctx.bucket)}</Name>"
            f"<Prefix>{xml_esc(prefix)}</Prefix>"
            f"<KeyCount>{len(contents_xml)}</KeyCount>"
            "<IsTruncated>false</IsTruncated>" + "".join(contents_xml) + "</ListBucketResult>",
        )

    def _serve_object(self, key: str, end: float) -> None:
        """Return one object (whole or RFC-7233 Range slice) from the bucket."""
        obj = _find_s3_key(self.ctx.client, self.ctx.root_id, key, end)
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
            stream: Iterator[bytes] = iter_remote_slices(self.ctx.client, link, lo, cnt)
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

        stream = iter_remote_slices(self.ctx.client, link, 0, size) if size > 0 else iter(())
        first = next(stream, b"")
        self.send_response(200)
        self.send_header("ETag", etag)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(size))
        self.end_headers()
        self.wfile.write(first)
        for chunk in stream:
            self.wfile.write(chunk)
