"""HTTP `Range` parser and `RemoteVirtualFile` random-access reader across Gofile, `.gftpack`, and `.gftenc`."""

import re
import threading
import time
from collections.abc import Iterator
from typing import Any, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, trusted_download_url
from gofile_tool.transfers.crypto import (
    ENCRYPTED_SUFFIX,
    HEADER_V1_LEN,
    HEADER_V2_LEN,
    MAGIC,
    MAGIC_V2,
    _parse_header_bytes,
    decrypt_range,
    encrypted_geometry,
    read_header,
)
from gofile_tool.transfers.fetch import FetchState, fetch_with_retries, transient_status_error
from gofile_tool.transfers.pack import MANIFEST_SUFFIX, _load_manifest

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_CONTENT_RANGE_RE = re.compile(r"^bytes (\d+)-(\d+)/(\d+|\*)$", re.IGNORECASE)

# Gateway GET bodies are relayed in windows of this size: memory stays bounded and a
# truncated store response can be resumed instead of being sent as a short body.
STREAM_WINDOW_BYTES = 4 << 20


def parse_http_range(range_header: Optional[str], total_size: int) -> Optional[tuple[int, int]]:
    """Parse `Range: bytes=lo-hi` into inclusive `(start, end)`. Raise `ValueError` on 416."""
    if not range_header:
        return None
    m = _RANGE_RE.match(range_header.strip())
    if not m or total_size <= 0:
        raise ValueError("Invalid or unsatisfiable HTTP Range")
    start_s, end_s = m.group(1), m.group(2)
    if not start_s and not end_s:
        raise ValueError("Empty HTTP Range bounds")
    if not start_s:
        suffix = int(end_s)
        if suffix <= 0:
            raise ValueError("Zero suffix Range")
        start = max(0, total_size - suffix)
        return start, total_size - 1
    start = int(start_s)
    if start >= total_size:
        raise ValueError("Range start past EOF")
    end = total_size - 1 if not end_s else min(total_size - 1, int(end_s))
    if end < start:
        raise ValueError("Range end precedes start")
    return start, end


def fetch_remote_slice(client: Any, link: str, offset: int, length: int) -> bytes:
    """Fetch exact `[offset, offset + length)` from a Gofile download URL via `HTTP Range`."""
    if length <= 0:
        return b""
    url = trusted_download_url(link)
    end_deadline = time.monotonic() + float(getattr(client, "deadline", 300))
    headers = {
        "Cookie": f"accountToken={client.token}",
        "Accept-Encoding": "identity",
        "Range": f"bytes={offset}-{offset + length - 1}",
    }

    def fetch(state: FetchState) -> bytes:
        """Fetch one byte window, slicing it from a full-body response when needed."""
        out = bytearray()
        with client.session() as s:
            with s.get(
                url,
                headers=headers,
                stream=True,
                timeout=client.remaining(end_deadline),
                allow_redirects=True,
            ) as r:
                state.retry_after = r.headers.get("Retry-After")
                if r.status_code == 206:
                    content_range = _CONTENT_RANGE_RE.fullmatch(r.headers.get("Content-Range", ""))
                    if content_range is None:
                        raise GofileError("INTEGRITY_ERROR", "Invalid upstream Content-Range")
                    first, last = int(content_range[1]), int(content_range[2])
                    total = content_range[3]
                    if (
                        first != offset
                        or last < first
                        or last >= offset + length
                        or (total != "*" and int(total) <= last)
                    ):
                        raise GofileError("INTEGRITY_ERROR", "Unexpected upstream Content-Range")
                    expected = last - first + 1
                    for chunk in r.iter_content(1 << 20):
                        if chunk:
                            if len(out) + len(chunk) > expected:
                                raise GofileError("INTEGRITY_ERROR", "Upstream range body too long")
                            out.extend(chunk)
                    return bytes(out)
                if r.status_code == 200:
                    # Server returned full body; slice the requested window safely:
                    pos = 0
                    want_end = offset + length
                    for chunk in r.iter_content(1 << 20):
                        if not chunk:
                            continue
                        c_end = pos + len(chunk)
                        if c_end > offset and pos < want_end:
                            lo = max(0, offset - pos)
                            hi = min(len(chunk), want_end - pos)
                            out.extend(chunk[lo:hi])
                        pos = c_end
                        if pos >= want_end:
                            break
                    return bytes(out)
                raise transient_status_error(r.status_code, "Remote slice")

    return fetch_with_retries(client, end_deadline, fetch, "Remote slice")


def iter_remote_slices(
    client: Any, link: str, offset: int, length: int, *, window: Optional[int] = None
) -> Iterator[bytes]:
    """Yield `[offset, offset + length)` in bounded windows and never end short silently.

    A store response shorter than its window is resumed from the next byte; a window that returns
    nothing raises instead of producing a truncated body.
    """
    step = window if window and window > 0 else STREAM_WINDOW_BYTES
    end = offset + length
    pos = offset
    while pos < end:
        piece = fetch_remote_slice(client, link, pos, min(step, end - pos))
        if not piece:
            raise GofileError("NETWORK_ERROR", f"Remote slice ended early at offset {pos}")
        yield piece
        pos += len(piece)


class RemoteVirtualFile:
    """Random-access virtual file backed by a raw remote file, `.gftenc`, or `.gftpack`."""

    def __init__(
        self,
        client: Any,
        *,
        name: str,
        size: int,
        mode: str,
        link: str = "",
        cipher_size: int = 0,
        passphrase: Optional[str] = None,
        private_key: Optional[str] = None,
        pack_parts: Optional[list[dict[str, Any]]] = None,
        header_probe: Optional[bytes] = None,
    ) -> None:
        self.client = client
        self.name = name
        self.size = size
        self.mode = mode
        self._link = link
        self._cipher_size = cipher_size
        self._passphrase = passphrase
        self._private_key = private_key
        self._pack_parts = pack_parts or []
        # The header bytes the catalog already fetched, and the key derived from them on first use.
        self._probe = header_probe
        self._header: Optional[tuple[bytes, bytes, Any, int]] = None
        self._header_lock = threading.Lock()

    def _fetch_cipher(self, cipher_offset: int, byte_count: int) -> bytes:
        """Fetch one slice of the encrypted object."""
        return fetch_remote_slice(self.client, self._link, cipher_offset, byte_count)

    def _stream_header(self) -> tuple[bytes, bytes, Any, int]:
        """Derive the stream key once for this file; every later range read reuses it.

        Deriving a key costs 200,000 PBKDF2 rounds or one Argon2id pass, so deriving it again for
        every range read made a multi-window read pay that price for each 4 MiB window.
        """
        with self._header_lock:
            if self._header is None:
                if self._probe is not None:
                    self._header = _parse_header_bytes(
                        self._probe, passphrase=self._passphrase, private_key=self._private_key
                    )
                else:
                    self._header = read_header(
                        self._fetch_cipher,
                        self._cipher_size,
                        passphrase=self._passphrase,
                        private_key=self._private_key,
                    )
            return self._header

    def read_range(self, offset: int, length: int) -> bytes:
        """Read `[offset, min(size, offset + length))` in O(1) network seeks."""
        if offset < 0 or length <= 0 or offset >= self.size:
            return b""
        want = min(length, self.size - offset)
        if self.mode == "raw":
            return fetch_remote_slice(self.client, self._link, offset, want)
        if self.mode == "encrypted":
            return decrypt_range(
                self._fetch_cipher,
                self._cipher_size,
                offset,
                want,
                header=self._stream_header(),
            )
        # mode == "pack": stitch intersecting shards
        end_excl = offset + want
        pieces: list[bytes] = []
        for part in self._pack_parts:
            p_off = int(part["offset"])
            p_size = int(part["size"])
            p_end = p_off + p_size
            if p_end <= offset or p_off >= end_excl:
                continue
            sub_lo = max(offset, p_off) - p_off
            sub_hi = min(end_excl, p_end) - p_off
            pieces.append(
                fetch_remote_slice(self.client, str(part["link"]), sub_lo, sub_hi - sub_lo)
            )
        return b"".join(pieces)

    def iter_range(
        self, offset: int, length: int, *, window: Optional[int] = None
    ) -> Iterator[bytes]:
        """Yield `[offset, min(size, offset + length))` window by window (constant memory)."""
        if offset < 0 or length <= 0 or offset >= self.size:
            return
        step = window if window and window > 0 else STREAM_WINDOW_BYTES
        end = offset + min(length, self.size - offset)
        pos = offset
        while pos < end:
            piece = self.read_range(pos, min(step, end - pos))
            if not piece:
                raise GofileError("NETWORK_ERROR", f"Remote read ended early at offset {pos}")
            yield piece
            pos += len(piece)


def build_virtual_catalog(
    client: Any,
    code: str,
    *,
    password: Optional[str] = None,
    passphrase: Optional[str] = None,
    private_key: Optional[str] = None,
) -> dict[str, RemoteVirtualFile]:
    """Index `code` into a flat `{virtual_name: RemoteVirtualFile}` map (auto-unwrapping `.gftpack` & `.gftenc`)."""
    if not client.token:
        client.new_account()
    end = time.monotonic() + float(getattr(client, "deadline", 300))
    files = client.walk(code, password=password, _end=end)
    by_name = {component(str(f["name"])): f for f in files if isinstance(f.get("name"), str)}

    manifests = [f for nm, f in by_name.items() if nm.endswith(MANIFEST_SUFFIX)]
    if len(manifests) == 1:
        m_item = manifests[0]
        m_raw = fetch_remote_slice(client, str(m_item["link"]), 0, int(m_item["size"]))
        manifest = _load_manifest(m_raw)
        resolved_parts: list[dict[str, Any]] = []
        for p in manifest["parts"]:
            p_item = by_name.get(component(p["name"]))
            if p_item is None:
                raise GofileError("INTEGRITY_ERROR", f"Missing pack shard: {p['name']}")
            resolved_parts.append({**p, "link": str(p_item["link"])})
        vname = component(manifest["original_name"])
        return {
            vname: RemoteVirtualFile(
                client,
                name=vname,
                size=int(manifest["total_size"]),
                mode="pack",
                pack_parts=resolved_parts,
            )
        }

    catalog: dict[str, RemoteVirtualFile] = {}
    for nm, f in by_name.items():
        fsize = int(f.get("size") or 0)
        flink = str(f.get("link") or "")
        if nm.endswith(ENCRYPTED_SUFFIX) and (passphrase or private_key):
            probe = fetch_remote_slice(client, flink, 0, min(HEADER_V2_LEN, fsize))
            if probe.startswith(MAGIC_V2):
                plain_sz, _ = encrypted_geometry(fsize, HEADER_V2_LEN)
            elif probe.startswith(MAGIC):
                plain_sz, _ = encrypted_geometry(fsize, HEADER_V1_LEN)
            else:
                raise GofileError("INTEGRITY_ERROR", f"Unrecognized encrypted header on {nm}")
            plain_name = component(nm[: -len(ENCRYPTED_SUFFIX)])
            catalog[plain_name] = RemoteVirtualFile(
                client,
                name=plain_name,
                size=plain_sz,
                mode="encrypted",
                link=flink,
                cipher_size=fsize,
                passphrase=passphrase,
                private_key=private_key,
                header_probe=probe,
            )
        else:
            catalog[nm] = RemoteVirtualFile(client, name=nm, size=fsize, mode="raw", link=flink)
    return catalog
