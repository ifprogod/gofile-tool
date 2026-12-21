"""Pack wire compression: adaptive per-part codecs, spooling, and streaming decode.

`pack-upload` may send a part as `deflate` (stdlib, always available) or `zstd`
(the optional ``gofile-tool[zstd]`` extra) when a sampled prefix promises a clear
bandwidth win; the manifest records the codec per part and every download/heal
path decodes back to the plaintext bytes the digests cover.
"""

from __future__ import annotations

import hashlib
import importlib
import zlib
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.source import open_source

DEFLATE = "deflate"
ZSTD = "zstd"
CODECS = (DEFLATE, ZSTD)

# A part is compressed only when its sampled prefix already promises a clear
# win; already-compressed media stays raw and never pays the CPU.
SAMPLE_BYTES = 1 << 20
SAMPLE_RATIO_LIMIT = 0.90
# The full spool re-checks the promise so a lucky sample cannot commit a part
# that barely shrank.
FULL_RATIO_LIMIT = 0.95
_DEFLATE_LEVEL = 6
_ZSTD_LEVEL = 3


def _try_zstd() -> Any:
    """Return the `zstandard` module or `None` when the extra is not installed."""
    try:
        return importlib.import_module("zstandard")
    except ImportError:
        return None


def _zstd_missing() -> GofileError:
    return GofileError(
        "INVALID_INPUT",
        "Pack part zstd compression requires `pip install 'gofile-tool[zstd]'`",
    )


def _compressobj(codec: str) -> Any:
    if codec == DEFLATE:
        return zlib.compressobj(_DEFLATE_LEVEL)
    if codec == ZSTD:
        zstd = _try_zstd()
        if zstd is None:
            raise _zstd_missing()
        return zstd.ZstdCompressor(level=_ZSTD_LEVEL).compressobj()
    raise GofileError("SCHEMA_ERROR", f"Unknown pack compression codec: {codec}")


def sample_codec(src: Path, offset: int, length: int) -> str | None:
    """Pick a codec for `[offset, offset + length)` by compressing a bounded prefix.

    Returns `None` when no codec promises to save at least 10% on the sample, so
    incompressible content (already-compressed media) takes the raw path.
    """
    if length <= 0:
        return None
    with open_source(src) as fh:
        fh.seek(offset)
        sample = fh.read(min(SAMPLE_BYTES, length))
    if not sample:
        return None
    best: str | None = None
    best_ratio = 1.0
    deflate_ratio = len(zlib.compress(sample, _DEFLATE_LEVEL)) / len(sample)
    if deflate_ratio <= SAMPLE_RATIO_LIMIT:
        best, best_ratio = DEFLATE, deflate_ratio
    zstd = _try_zstd()
    if zstd is not None:
        zstd_ratio = len(zstd.ZstdCompressor(level=_ZSTD_LEVEL).compress(sample)) / len(sample)
        if zstd_ratio <= SAMPLE_RATIO_LIMIT and zstd_ratio < best_ratio * 0.97:
            best = ZSTD
    return best


def compress_from(fh: Any, length: int, codec: str, dest: Path) -> tuple[str, str, int]:
    """Compress `length` bytes from the current position of `fh` into `dest`.

    Returns `(plaintext_sha256, wire_md5, wire_len)`: the digests the manifest
    records (plaintext) and the one the upload server echoes (wire bytes).
    """
    plain_sha = hashlib.sha256()
    wire_md5 = hashlib.md5(usedforsecurity=False)
    compressor = _compressobj(codec)
    wire_len = 0
    with open(dest, "wb") as out:
        remaining = length
        while remaining > 0:
            buf = fh.read(min(1 << 20, remaining))
            if not buf:
                raise GofileError("INTEGRITY_ERROR", "Source truncated during pack upload")
            plain_sha.update(buf)
            wire = compressor.compress(buf)
            out.write(wire)
            wire_md5.update(wire)
            wire_len += len(wire)
            remaining -= len(buf)
        tail = compressor.flush()
        out.write(tail)
        wire_md5.update(tail)
        wire_len += len(tail)
    return plain_sha.hexdigest(), wire_md5.hexdigest(), wire_len


def compress_part(
    src: Path, offset: int, length: int, codec: str, dest: Path
) -> tuple[str, str, int]:
    """Compress `[offset, offset + length)` of `src` into `dest` (see `compress_from`)."""
    with open_source(src) as fh:
        fh.seek(offset)
        return compress_from(fh, length, codec, dest)


def prepare_spool(
    src: Path, offset: int, length: int, codec: str, dest: Path
) -> tuple[str, str, int] | None:
    """Compress one candidate part, returning `None` when the full ratio disappoints."""
    plain_sha, wire_md5, wire_len = compress_part(src, offset, length, codec, dest)
    if wire_len > FULL_RATIO_LIMIT * length:
        return None
    return plain_sha, wire_md5, wire_len


def compress_bytes(payload: bytes, codec: str) -> bytes:
    """Compress an in-memory buffer with `codec` (used by heal staging)."""
    if not payload:
        return b""
    compressor = _compressobj(codec)
    wire: bytes = compressor.compress(payload) + compressor.flush()
    return wire


class PartDecoder:
    """Streaming wire-bytes to plaintext decoder for one pack part.

    Codec defects surface as `GofileError("INTEGRITY_ERROR")` so the download
    and heal paths classify them as corruption (healable from parity), never as
    unexpected crashes.
    """

    def __init__(self, codec: str) -> None:
        if codec == DEFLATE:
            self._obj: Any = zlib.decompressobj()
        elif codec == ZSTD:
            zstd = _try_zstd()
            if zstd is None:
                raise _zstd_missing()
            self._obj = zstd.ZstdDecompressor().decompressobj()
        else:
            raise GofileError("SCHEMA_ERROR", f"Unknown pack compression codec: {codec}")

    def feed(self, wire: bytes) -> bytes:
        """Decode the next wire chunk to plaintext bytes."""
        try:
            out: bytes = self._obj.decompress(wire)
            return out
        except Exception as exc:  # zlib.error / ZstdError and friends
            raise GofileError("INTEGRITY_ERROR", "Corrupt compressed pack part") from exc

    def finish(self) -> None:
        """Assert the wire stream ended cleanly at a frame boundary."""
        try:
            if not getattr(self._obj, "eof", False):
                raise GofileError("INTEGRITY_ERROR", "Truncated compressed pack part")
            if getattr(self._obj, "unused_data", b""):
                raise GofileError("INTEGRITY_ERROR", "Corrupt compressed pack part")
        except GofileError:
            raise
        except Exception as exc:
            raise GofileError("INTEGRITY_ERROR", "Corrupt compressed pack part") from exc


def decode_bytes(payload: bytes, codec: str) -> bytes:
    """Decode a whole in-memory wire buffer, verifying the frame boundary."""
    decoder = PartDecoder(codec)
    out = decoder.feed(payload)
    decoder.finish()
    return out
