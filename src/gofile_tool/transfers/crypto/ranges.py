"""Random-access decryption of frame-aligned byte ranges."""

import struct
from typing import Any, Callable, Optional

from gofile_tool.errors import GofileError

from .common import FRAME_PLAIN_BYTES, GCM_TAG_LEN, HEADER_V2_LEN
from .stream import _aad, _chunk_nonce, _parse_header_bytes

FULL_WIRE_FRAME = 4 + FRAME_PLAIN_BYTES + GCM_TAG_LEN


def encrypted_geometry(cipher_size: int, header_len: int) -> tuple[int, int]:
    """Compute `(plain_size, num_frames)` in O(1) from total `cipher_size` and `header_len`."""
    payload = cipher_size - header_len
    min_frame = 4 + GCM_TAG_LEN
    if payload < min_frame:
        raise GofileError("INTEGRITY_ERROR", "Ciphertext smaller than minimum AEAD frame")
    num_frames = 1 if payload <= FULL_WIRE_FRAME else ((payload - 1) // FULL_WIRE_FRAME) + 1
    rem_wire = payload - (num_frames - 1) * FULL_WIRE_FRAME
    if rem_wire < min_frame:
        raise GofileError("INTEGRITY_ERROR", "Malformed final AEAD frame boundary")
    plain_size = (num_frames - 1) * FRAME_PLAIN_BYTES + (rem_wire - min_frame)
    return plain_size, num_frames


def read_header(
    read_at: Callable[[int, int], bytes],
    cipher_size: int,
    *,
    passphrase: Optional[str] = None,
    private_key: Optional[str] = None,
) -> tuple[bytes, bytes, Any, int]:
    """Read and parse the stream header once: `(magic, base_nonce, aesgcm, header_len)`.

    Deriving the key is deliberately expensive (200,000 PBKDF2 rounds, or one Argon2id pass), so a
    caller that reads many ranges of one stream keeps this result and passes it to `decrypt_range`
    instead of letting every read derive the key again.
    """
    head = read_at(0, min(HEADER_V2_LEN, cipher_size))
    return _parse_header_bytes(head, passphrase=passphrase, private_key=private_key)


def decrypt_range(
    read_at: Callable[[int, int], bytes],
    cipher_size: int,
    offset: int,
    length: int,
    *,
    passphrase: Optional[str] = None,
    private_key: Optional[str] = None,
    header: Optional[tuple[bytes, bytes, Any, int]] = None,
) -> bytes:
    """O(1) random-access AEAD decryption of `[offset, offset + length)` in plaintext space.

    `read_at(cipher_offset, byte_count)` reads from a local file descriptor (`os.pread`) or fetches
    an exact remote `HTTP Range` slice without downloading the entire file. Without `header` the
    stream header is read and the key derived for this call; pass the result of `read_header` to
    reuse a key that was already derived for this stream.
    """
    if offset < 0 or length < 0:
        raise GofileError("INVALID_INPUT", "Decryption offset and length must be non-negative")
    if header is None:
        header = read_header(read_at, cipher_size, passphrase=passphrase, private_key=private_key)
    magic, base_nonce, aesgcm, header_len = header
    plain_size, num_frames = encrypted_geometry(cipher_size, header_len)
    if offset >= plain_size or length == 0:
        return b""
    end_excl = min(plain_size, offset + length)

    first_frame = offset // FRAME_PLAIN_BYTES
    last_frame = (end_excl - 1) // FRAME_PLAIN_BYTES

    c_start = header_len + first_frame * FULL_WIRE_FRAME
    c_end = (
        cipher_size
        if last_frame == num_frames - 1
        else header_len + (last_frame + 1) * FULL_WIRE_FRAME
    )
    window = read_at(c_start, c_end - c_start)
    if len(window) != c_end - c_start:
        raise GofileError("INTEGRITY_ERROR", "Short ciphertext read during random-access decrypt")

    decrypt_fn = aesgcm.decrypt
    out_parts: list[bytes] = []
    pos = 0
    for f_idx in range(first_frame, last_frame + 1):
        (ct_len,) = struct.unpack(">I", window[pos : pos + 4])
        pos += 4
        ct = window[pos : pos + ct_len]
        if len(ct) != ct_len:
            raise GofileError(
                "INTEGRITY_ERROR", "Corrupt frame length during random-access decrypt"
            )
        pos += ct_len
        is_final = f_idx == num_frames - 1
        try:
            pt: bytes = decrypt_fn(
                _chunk_nonce(base_nonce, f_idx), ct, _aad(magic, f_idx, is_final)
            )
        except Exception:
            raise GofileError(
                "INTEGRITY_ERROR", "Random-access decryption failed: wrong key or tampered frame"
            ) from None
        frame_plain_start = f_idx * FRAME_PLAIN_BYTES
        slice_lo = max(0, offset - frame_plain_start)
        slice_hi = min(len(pt), end_excl - frame_plain_start)
        out_parts.append(pt[slice_lo:slice_hi])

    return b"".join(out_parts)
