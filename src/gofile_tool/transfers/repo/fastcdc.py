"""Gear-hash content-defined chunking (FastCDC)."""

import hashlib
from collections.abc import Iterator
from typing import BinaryIO

from gofile_tool.errors import GofileError

from .common import DEFAULT_AVG_CHUNK, DEFAULT_MAX_CHUNK, DEFAULT_MIN_CHUNK

_GEAR_TABLE: tuple[int, ...] = tuple(
    int.from_bytes(hashlib.sha256(f"GFT-FASTCDC-GEAR-{b}".encode("ascii")).digest()[:8], "big")
    for b in range(256)
)


def _mask_for_bits(bits: int) -> int:
    # Spread `bits` active 1-bits evenly across the upper 48 bits of a 64-bit Gear fingerprint:
    mask = 0
    step = max(1, 48 // max(1, bits))
    for i in range(bits):
        bit_pos = 63 - (i * step) % 56
        mask |= 1 << bit_pos
    return mask


_MASK64 = 0xFFFFFFFFFFFFFFFF
# The fingerprint is 64 bits wide, so folding it back to 64 bits once per 64 input bytes
# keeps it small without changing any mask test (the masks only inspect bits 0..63).
_SCAN_BLOCK = 64


def _scan(buf: bytearray, start: int, stop: int, fp: int, mask: int, none: int) -> tuple[int, int]:
    """Find the first byte in `[start, stop)` whose Gear fingerprint clears `mask`.

    Returns `(cut, fp)` with `cut` one past the matching byte and `fp` the fingerprint at
    that point, or `(none, fp)` when no byte matches. The hot loop carries no index and no
    per-byte truncation; a hit re-scans its 64-byte block from the saved fingerprint, which
    is exact because the fingerprint depends only on the last 64 bytes.
    """
    gear = _GEAR_TABLE
    pos = start
    while pos < stop:
        block_end = min(pos + _SCAN_BLOCK, stop)
        fp0 = fp
        for b in buf[pos:block_end]:
            fp = (fp << 1) + gear[b]
            if not fp & mask:
                break
        else:
            fp &= _MASK64
            pos = block_end
            continue
        f = fp0
        idx = pos
        while True:
            f = (f << 1) + gear[buf[idx]]
            if not f & mask:
                return idx + 1, f
            idx += 1
    return none, fp


def fastcdc_chunks(
    stream: BinaryIO,
    *,
    min_size: int = DEFAULT_MIN_CHUNK,
    avg_size: int = DEFAULT_AVG_CHUNK,
    max_size: int = DEFAULT_MAX_CHUNK,
) -> Iterator[bytes]:
    """Split `stream` into variable-length content-defined chunks via Gear-hash FastCDC."""
    if min_size < 1024 or avg_size < min_size or max_size < avg_size:
        raise GofileError(
            "INVALID_INPUT", "Invalid FastCDC bounds: require 1024 <= min <= avg <= max"
        )
    bits = max(2, avg_size.bit_length() - 1)
    mask_s = _mask_for_bits(bits + 1)
    mask_l = _mask_for_bits(max(1, bits - 1))

    buf = bytearray()
    eof = False
    while True:
        while len(buf) < max_size and not eof:
            chunk = stream.read(max_size - len(buf))
            if not chunk:
                eof = True
                break
            buf.extend(chunk)
        n = len(buf)
        if n == 0:
            return
        if n <= min_size:
            yield bytes(buf)
            if eof:
                return
            # Degenerate `min == max` bounds: fixed-size chunks, the stream continues.
            buf.clear()
            continue

        limit_s = min(n, avg_size)
        cut, fp = _scan(buf, min_size, limit_s, 0, mask_s, n)
        if cut == n and limit_s < n:
            cut, fp = _scan(buf, limit_s, n, fp, mask_l, n)

        out = bytes(buf[:cut])
        del buf[:cut]
        yield out
