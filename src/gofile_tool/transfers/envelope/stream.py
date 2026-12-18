"""Envelope stream encryption, header parsing, and decryption."""

from __future__ import annotations

import json
import secrets
import struct
from collections.abc import Iterable
from typing import Any, BinaryIO

from gofile_tool.errors import GofileError
from gofile_tool.transfers.crypto import _x25519_decapsulate

from .common import ENVELOPE_VERSION, FRAME_BYTES
from .keys import _aesgcm, _header_bytes, _nonce, _passphrase_kek, _unwrap, build_header

MAGIC_V3 = b"GFTENC03"


MAX_HEADER_BYTES = 1 << 20


_FINAL_FLAG = 0x80000000


def encrypt_stream(
    source: BinaryIO,
    destination: BinaryIO,
    *,
    passphrases: Iterable[str] = (),
    recipient_pubkeys: Iterable[str] = (),
    kdf: str = "argon2id",
) -> dict[str, Any]:
    """Encrypt `source` into `destination` as a `GFTENC03` stream and return its summary."""
    header, data_key = build_header(
        passphrases=passphrases, recipient_pubkeys=recipient_pubkeys, kdf=kdf
    )
    header_raw = _header_bytes(header)
    if len(header_raw) > MAX_HEADER_BYTES:
        raise GofileError("LIMIT_EXCEEDED", "GFTENC03 header is too large")
    nonce_prefix = secrets.token_bytes(8)
    destination.write(MAGIC_V3)
    destination.write(struct.pack(">I", len(header_raw)))
    destination.write(header_raw)
    destination.write(nonce_prefix)
    aad = MAGIC_V3 + struct.pack(">I", len(header_raw)) + header_raw
    counter = 0
    total = 0
    current = source.read(FRAME_BYTES)
    while True:
        following = source.read(FRAME_BYTES)
        final = not following
        ciphertext = _aesgcm(data_key).encrypt(_nonce(nonce_prefix, counter), current, aad)
        length_field = len(ciphertext) | (_FINAL_FLAG if final else 0)
        destination.write(struct.pack(">I", length_field))
        destination.write(ciphertext)
        total += len(current)
        if final:
            break
        current = following
        counter += 1
        if counter >= _FINAL_FLAG:
            raise GofileError("LIMIT_EXCEEDED", "GFTENC03 has too many frames")
    return {
        "ok": True,
        "version": ENVELOPE_VERSION,
        "recipients": len(header["recipients"]),
        "plaintext_bytes": total,
        "frame_bytes": FRAME_BYTES,
    }


def _read_exact(stream: BinaryIO, size: int, label: str) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise GofileError("INTEGRITY_ERROR", f"Truncated GFTENC03 {label}")
    return data


def read_header(source: BinaryIO) -> tuple[dict[str, Any], bytes, bytes]:
    """Read and validate the envelope header, nonce prefix, and associated data."""
    magic = _read_exact(source, len(MAGIC_V3), "magic")
    if magic != MAGIC_V3:
        raise GofileError("INVALID_INPUT", "Not a GFTENC03 envelope")
    raw_len = struct.unpack(">I", _read_exact(source, 4, "header length"))[0]
    if raw_len > MAX_HEADER_BYTES:
        raise GofileError("LIMIT_EXCEEDED", "GFTENC03 header is too large")
    header_raw = _read_exact(source, raw_len, "header")
    try:
        header = json.loads(header_raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise GofileError("SCHEMA_ERROR", "GFTENC03 header is malformed") from None
    if not isinstance(header, dict) or header.get("version") != ENVELOPE_VERSION:
        raise GofileError("SCHEMA_ERROR", "Unsupported GFTENC03 header version")
    if not isinstance(header.get("recipients"), list) or not header["recipients"]:
        raise GofileError("SCHEMA_ERROR", "GFTENC03 header has no recipients")
    nonce_prefix = _read_exact(source, 8, "nonce prefix")
    aad = MAGIC_V3 + struct.pack(">I", raw_len) + header_raw
    return header, nonce_prefix, aad


def _entry_bytes(entry: dict[str, Any], field: str, size: int) -> bytes:
    try:
        value = bytes.fromhex(str(entry[field]))
    except (KeyError, TypeError, ValueError):
        raise GofileError("SCHEMA_ERROR", f"Malformed GFTENC03 recipient {field}") from None
    if len(value) != size:
        raise GofileError("SCHEMA_ERROR", f"Malformed GFTENC03 recipient {field}")
    return value


def _unwrap_data_key(
    header: dict[str, Any], *, passphrase: str | None, private_key: str | None
) -> bytes:
    errors = 0
    for entry in header["recipients"]:
        if not isinstance(entry, dict):
            raise GofileError("SCHEMA_ERROR", "Malformed GFTENC03 recipient entry")
        kind = entry.get("type")
        try:
            if kind == "passphrase" and passphrase:
                salt = _entry_bytes(entry, "salt", 16)
                kek = _passphrase_kek(passphrase, str(entry.get("kdf", "pbkdf2")), salt)
                return _unwrap(entry, kek)
            if kind == "x25519" and private_key:
                salt = _entry_bytes(entry, "salt", 16)
                ephemeral = _entry_bytes(entry, "ephemeral", 32)
                kek = _x25519_decapsulate(private_key, ephemeral, salt)
                return _unwrap(entry, kek)
        except GofileError as error:
            if error.code != "AUTH_REQUIRED":
                raise
            errors += 1
            continue
    if errors:
        raise GofileError("AUTH_REQUIRED", "No supplied credential matches a GFTENC03 recipient")
    raise GofileError("AUTH_REQUIRED", "GFTENC03 requires a passphrase or recipient private key")


def decrypt_stream(
    source: BinaryIO,
    destination: BinaryIO,
    *,
    passphrase: str | None = None,
    private_key: str | None = None,
) -> dict[str, Any]:
    """Decrypt a `GFTENC03` stream from `source` into `destination`."""
    header, nonce_prefix, aad = read_header(source)
    data_key = _unwrap_data_key(header, passphrase=passphrase, private_key=private_key)
    raw_frame_bytes = header.get("frame_bytes", FRAME_BYTES)
    if isinstance(raw_frame_bytes, bool) or not isinstance(raw_frame_bytes, int):
        raise GofileError("SCHEMA_ERROR", "GFTENC03 frame size is malformed")
    frame_bytes = raw_frame_bytes
    if not 1024 <= frame_bytes <= 64 * 1024 * 1024:
        raise GofileError("SCHEMA_ERROR", "GFTENC03 frame size is out of bounds")
    counter = 0
    total = 0
    while True:
        raw_len = source.read(4)
        if not raw_len:
            raise GofileError("INTEGRITY_ERROR", "GFTENC03 is missing its final frame")
        if len(raw_len) != 4:
            raise GofileError("INTEGRITY_ERROR", "Truncated GFTENC03 frame length")
        length_field = struct.unpack(">I", raw_len)[0]
        final = bool(length_field & _FINAL_FLAG)
        length = length_field & ~_FINAL_FLAG
        if length > frame_bytes + 16:
            raise GofileError("INTEGRITY_ERROR", "GFTENC03 frame length exceeds bound")
        ciphertext = _read_exact(source, length, "frame")
        try:
            plaintext = _aesgcm(data_key).decrypt(_nonce(nonce_prefix, counter), ciphertext, aad)
        except Exception:
            raise GofileError("INTEGRITY_ERROR", "GFTENC03 frame authentication failed") from None
        destination.write(plaintext)
        total += len(plaintext)
        if final:
            if source.read(1):
                raise GofileError("INTEGRITY_ERROR", "GFTENC03 has trailing data after final frame")
            break
        counter += 1
    return {
        "ok": True,
        "version": ENVELOPE_VERSION,
        "plaintext_bytes": total,
        "recipients": len(header["recipients"]),
    }
