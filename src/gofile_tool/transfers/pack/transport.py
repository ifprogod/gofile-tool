"""Chunk upload transport: slice streams, Merkle roots, and zero-disk posts."""

import hashlib
import io
import os
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import requests
from requests_toolbelt.multipart.encoder import MultipartEncoder

from gofile_tool.api.transport import decode_response
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.source import identity, open_source, unchanged
from gofile_tool.transfers.upload import UPLOAD_URL, UploadMixin, _validated_upload_response
from gofile_tool.transfers.upload_regions import REGIONAL_UPLOAD_URLS, probe_fastest_region


class _SliceStream:
    """Bounded read-only view over `[offset, offset + length)` of an open file descriptor."""

    def __init__(
        self,
        fh: Any,
        offset: int,
        length: int,
        snapshot: dict[str, int],
        client: Any,
        end: float,
    ) -> None:
        self._fh = fh
        self._offset = offset
        self._length = length
        self._pos = 0
        self._snapshot = snapshot
        self._client = client
        self._end = end
        self.sha256 = hashlib.sha256()
        self.md5 = hashlib.md5(usedforsecurity=False)
        self._fh.seek(offset)

    @property
    def len(self) -> int:
        """Return the number of unread bytes of the slice."""
        return self._length - self._pos

    def read(self, size: int = -1) -> bytes:
        """Return the next slice bytes after checking the deadline and the source."""
        self._client.remaining(self._end)
        unchanged(self._fh, self._snapshot)
        rem = self._length - self._pos
        if rem <= 0:
            return b""
        want = rem if (size is None or size < 0) else min(size, rem, 1 << 20)
        buf: bytes = self._fh.read(want)
        if not buf:
            raise GofileError("INTEGRITY_ERROR", "Source truncated during pack upload")
        self._pos += len(buf)
        self.sha256.update(buf)
        self.md5.update(buf)
        self._client.limiter.consume(
            len(buf), self._end, getattr(self._client, "cancel_event", None)
        )
        return buf


def _merkle_root(hex_digests: Sequence[str]) -> str:
    h = hashlib.sha256(b"GFTPACK-MERKLE-V2\n")
    for idx, digest in enumerate(hex_digests):
        h.update(f"{idx}:{digest}\n".encode("ascii"))
    return h.hexdigest()


def _resolve_upload_url(client: Any, end: float) -> str:
    region = getattr(client, "upload_region", "auto")
    if region == "auto":
        return UPLOAD_URL
    if region == "fastest":
        cached = getattr(client, "_resolved_upload_url", None)
        if not isinstance(cached, str) or not cached:
            _, cached = probe_fastest_region(
                client.session, timeout=min(4.0, client.remaining(end))
            )
            client._resolved_upload_url = cached
        return cached
    return REGIONAL_UPLOAD_URLS[region]


def _can_stream_directly(client: Any) -> bool:
    if "upload" in getattr(client, "__dict__", {}):
        return False
    if getattr(type(client), "upload", None) is not UploadMixin.upload:
        return False
    return all(hasattr(client, attr) for attr in ("session", "remaining", "limiter", "deadline"))


def _upload_slice_zero_disk(
    client: Any,
    src: Path,
    part_name: str,
    offset: int,
    length: int,
    folder_id: str,
    end: float,
) -> dict[str, Any]:
    with open_source(src) as fh, client.session() as s:
        snap = identity(fh)
        stream = _SliceStream(fh, offset, length, snap, client, end)
        fields: dict[str, Any] = {
            "folderId": folder_id,
            "token": client.token,
            "file": (part_name, stream, "application/octet-stream"),
        }
        encoder = MultipartEncoder(fields)
        target_url = _resolve_upload_url(client, end)
        try:
            with s.post(
                target_url,
                data=encoder,
                headers={
                    "Content-Type": encoder.content_type,
                    "Authorization": "Bearer " + cast(str, client.token),
                },
                timeout=client.remaining(end),
                allow_redirects=False,
            ) as r:
                j = decode_response(r)
        except requests.RequestException:
            raise GofileError(
                "NETWORK_ERROR", "Pack part upload failed; completion is unknown."
            ) from None
        unchanged(fh, snap)
    d, _, _ = _validated_upload_response(j)
    remote_size = d.get("size")
    if remote_size is not None and remote_size != length:
        raise GofileError("INTEGRITY_ERROR", "Uploaded pack part size mismatch")
    remote_md5 = d.get("md5")
    if isinstance(remote_md5, str) and remote_md5 and remote_md5.lower() != stream.md5.hexdigest():
        raise GofileError("INTEGRITY_ERROR", "Uploaded pack part MD5 mismatch")
    return {
        "file_id": d["id"],
        "md5": remote_md5 or stream.md5.hexdigest(),
        "sha256": stream.sha256.hexdigest(),
    }


def _upload_bytes_zero_disk(
    client: Any,
    payload: bytes,
    filename: str,
    folder_id: str,
    end: float,
    content_type: str = "application/json",
) -> dict[str, Any]:
    bio = io.BytesIO(payload)
    sha_hex = hashlib.sha256(payload).hexdigest()
    md5_hex = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    fields: dict[str, Any] = {
        "folderId": folder_id,
        "token": client.token,
        "file": (filename, bio, content_type),
    }
    encoder = MultipartEncoder(fields)
    target_url = _resolve_upload_url(client, end)
    with client.session() as s:
        try:
            with s.post(
                target_url,
                data=encoder,
                headers={
                    "Content-Type": encoder.content_type,
                    "Authorization": "Bearer " + cast(str, client.token),
                },
                timeout=client.remaining(end),
                allow_redirects=False,
            ) as r:
                j = decode_response(r)
        except requests.RequestException:
            raise GofileError("NETWORK_ERROR", "Pack buffer upload failed") from None
    d, page, _ = _validated_upload_response(j)
    remote_md5 = d.get("md5")
    if isinstance(remote_md5, str) and remote_md5 and remote_md5.lower() != md5_hex:
        raise GofileError("INTEGRITY_ERROR", "Uploaded pack buffer MD5 mismatch")
    return {
        "file_id": d["id"],
        "page": page,
        "sha256": sha_hex,
        "md5": remote_md5 or md5_hex,
    }


def _upload_raw_buffer(
    client: Any, payload: bytes, filename: str, folder_id: str, end: float, direct: bool
) -> dict[str, Any]:
    if direct:
        return _upload_bytes_zero_disk(
            client, payload, filename, folder_id, end, content_type="application/octet-stream"
        )
    sha_hex = hashlib.sha256(payload).hexdigest()
    md5_hex = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    with tempfile.TemporaryDirectory(prefix="gft-pack-buf-") as tmpdir:
        # `filename` can come from a remote manifest: keep only its basename so
        # a crafted "../" name cannot escape the staging directory.
        pfile = Path(tmpdir) / Path(filename).name
        pfile.write_bytes(payload)
        res = client.upload(pfile, folder_id=folder_id, public=False)
    remote_md5 = res.get("md5")
    if isinstance(remote_md5, str) and remote_md5 and remote_md5.lower() != md5_hex:
        raise GofileError("INTEGRITY_ERROR", "Uploaded pack part MD5 mismatch")
    return {
        "file_id": res["file_id"],
        "page": res.get("link") or res.get("page"),
        "sha256": sha_hex,
        "md5": remote_md5 or md5_hex,
    }


def _upload_raw_file(
    client: Any, src: Path, filename: str, folder_id: str, end: float, direct: bool
) -> dict[str, Any]:
    """Upload a local file without loading it into memory (used by the gateways)."""
    size = src.stat().st_size
    if size == 0:
        return _upload_raw_buffer(client, b"", filename, folder_id, end, direct)
    sha = hashlib.sha256()
    md5 = hashlib.md5(usedforsecurity=False)
    with open(src, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            sha.update(chunk)
            md5.update(chunk)
    if direct:
        res = _upload_slice_zero_disk(client, src, filename, 0, size, folder_id, end)
        page = None
    else:
        with tempfile.TemporaryDirectory(prefix="gft-raw-") as tmpdir:
            named = Path(tmpdir) / Path(filename).name
            link = getattr(os, "link", None)
            if link is None:
                # A build without hard links (Termux on Android) always copies.
                shutil.copyfile(src, named)
            else:
                try:
                    link(src, named)
                except OSError:
                    shutil.copyfile(src, named)
            res = client.upload(named, folder_id=folder_id, public=False)
        page = res.get("link") or res.get("page")
    return {
        "file_id": res["file_id"],
        "page": page,
        "sha256": sha.hexdigest(),
        "md5": md5.hexdigest(),
    }
