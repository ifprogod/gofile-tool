"""Framed AES-GCM stream encryption and decryption."""

import hashlib
import os
import secrets
import struct
from typing import Any, BinaryIO, Optional

from gofile_tool.errors import GofileError

from .common import (
    FRAME_PLAIN_BYTES,
    GCM_TAG_LEN,
    HEADER_V2_LEN,
    MAGIC,
    MAGIC_V2,
    NONCE_LEN,
    SALT_LEN,
    X25519_KEY_LEN,
)
from .keys import (
    _derive_argon2id_key,
    _derive_key,
    _require_aesgcm,
    _x25519_decapsulate,
    _x25519_encapsulate,
)

HEADER_V1_LEN = len(MAGIC) + SALT_LEN + NONCE_LEN  # 36 bytes


MODE_PBKDF2 = 1


MODE_ARGON2ID = 2


MODE_X25519 = 3


def _chunk_nonce(base_nonce: bytes, index: int) -> bytes:
    prefix = base_nonce[:4]
    counter = int.from_bytes(base_nonce[4:], "big") ^ index
    return prefix + counter.to_bytes(8, "big")


def _aad(magic: bytes, index: int, is_final: bool) -> bytes:
    return magic + struct.pack(">QB", index, 1 if is_final else 0)


def encrypt_stream(
    source: BinaryIO,
    sink: BinaryIO,
    passphrase: Optional[str] = None,
    *,
    kdf: str = "pbkdf2",
    recipient_pubkey: Optional[str] = None,
) -> dict[str, object]:
    """Stream-encrypt `source` into `sink` using `GFTENC01` (default) or `GFTENC02`."""
    salt = secrets.token_bytes(SALT_LEN)
    base_nonce = secrets.token_bytes(NONCE_LEN)

    if recipient_pubkey is not None:
        key, eph_pub = _x25519_encapsulate(recipient_pubkey, salt)
        magic = MAGIC_V2
        header = MAGIC_V2 + bytes([MODE_X25519]) + salt + base_nonce + eph_pub
    elif kdf == "argon2id":
        key = _derive_argon2id_key(passphrase, salt)
        magic = MAGIC_V2
        header = MAGIC_V2 + bytes([MODE_ARGON2ID]) + salt + base_nonce + bytes(X25519_KEY_LEN)
    elif kdf == "pbkdf2":
        key = _derive_key(passphrase, salt)
        magic = MAGIC
        header = MAGIC + salt + base_nonce
    else:
        raise GofileError("INVALID_INPUT", f"Unsupported KDF mode: {kdf!r}")

    aesgcm = _require_aesgcm(key)
    encrypt_fn = aesgcm.encrypt
    sink.write(header)

    plain_sha = hashlib.sha256()
    plain_bytes = 0
    cipher_bytes = len(header)
    index = 0

    pending = source.read(FRAME_PLAIN_BYTES)
    while True:
        nxt = source.read(FRAME_PLAIN_BYTES) if pending else b""
        is_final = len(nxt) == 0
        plain_sha.update(pending)
        plain_bytes += len(pending)
        ct: bytes = encrypt_fn(
            _chunk_nonce(base_nonce, index), pending, _aad(magic, index, is_final)
        )
        sink.write(struct.pack(">I", len(ct)))
        sink.write(ct)
        cipher_bytes += 4 + len(ct)
        index += 1
        if is_final:
            break
        pending = nxt

    return {
        "envelope": magic.decode("ascii"),
        "plain_bytes": plain_bytes,
        "cipher_bytes": cipher_bytes,
        "plain_sha256": plain_sha.hexdigest(),
        "chunks": index,
    }


def _parse_header_bytes(
    head: bytes,
    *,
    passphrase: Optional[str] = None,
    private_key: Optional[str] = None,
) -> tuple[bytes, bytes, Any, int]:
    """Parse header prefix and return `(magic, base_nonce, aesgcm, header_len)`."""
    if len(head) >= HEADER_V1_LEN and head[: len(MAGIC)] == MAGIC:
        salt = head[len(MAGIC) : len(MAGIC) + SALT_LEN]
        base_nonce = head[len(MAGIC) + SALT_LEN : HEADER_V1_LEN]
        key = _derive_key(passphrase, salt)
        return MAGIC, base_nonce, _require_aesgcm(key), HEADER_V1_LEN

    if len(head) >= HEADER_V2_LEN and head[: len(MAGIC_V2)] == MAGIC_V2:
        mode = head[len(MAGIC_V2)]
        p = len(MAGIC_V2) + 1
        salt = head[p : p + SALT_LEN]
        base_nonce = head[p + SALT_LEN : p + SALT_LEN + NONCE_LEN]
        eph_pub = head[p + SALT_LEN + NONCE_LEN : HEADER_V2_LEN]
        if mode in (MODE_PBKDF2, MODE_ARGON2ID) and eph_pub != bytes(X25519_KEY_LEN):
            # Passphrase modes never use the X25519 field, so its only canonical value is
            # all-zero. Every other header byte already changes the key or the frame
            # nonces; rejecting this one makes any header modification detectable
            # without breaking existing GFTENC02 streams.
            raise GofileError(
                "INTEGRITY_ERROR",
                "GFTENC02 passphrase stream carries an unexpected ephemeral public key",
            )
        if mode == MODE_PBKDF2:
            key = _derive_key(passphrase, salt)
        elif mode == MODE_ARGON2ID:
            key = _derive_argon2id_key(passphrase, salt)
        elif mode == MODE_X25519:
            if not private_key:
                raise GofileError("INVALID_INPUT", "X25519 encrypted stream requires `private_key`")
            key = _x25519_decapsulate(private_key, eph_pub, salt)
        else:
            raise GofileError("INTEGRITY_ERROR", f"Unsupported GFTENC02 mode byte: {mode}")
        return MAGIC_V2, base_nonce, _require_aesgcm(key), HEADER_V2_LEN

    raise GofileError("INTEGRITY_ERROR", "Not a valid GFTENC01/GFTENC02 encrypted stream")


def decrypt_stream(
    source: BinaryIO,
    sink: BinaryIO,
    passphrase: Optional[str] = None,
    *,
    private_key: Optional[str] = None,
) -> dict[str, object]:
    """Stream-decrypt a `GFTENC01` or `GFTENC02` ciphertext stream into `sink`."""
    prefix = source.read(HEADER_V1_LEN)
    if len(prefix) == HEADER_V1_LEN and prefix[: len(MAGIC_V2)] == MAGIC_V2:
        rest = source.read(HEADER_V2_LEN - HEADER_V1_LEN)
        prefix = prefix + rest
    magic, base_nonce, aesgcm, _ = _parse_header_bytes(
        prefix, passphrase=passphrase, private_key=private_key
    )
    decrypt_fn = aesgcm.decrypt

    plain_sha = hashlib.sha256()
    plain_bytes = 0
    index = 0
    saw_final = False

    while True:
        raw_len = source.read(4)
        if not raw_len:
            break
        if len(raw_len) != 4:
            raise GofileError("INTEGRITY_ERROR", "Corrupt or trailing encrypted frame")
        (ct_len,) = struct.unpack(">I", raw_len)
        if ct_len < GCM_TAG_LEN or ct_len > FRAME_PLAIN_BYTES + 64:
            raise GofileError("INTEGRITY_ERROR", "Invalid encrypted frame length")
        ct = source.read(ct_len)
        if len(ct) != ct_len:
            raise GofileError("INTEGRITY_ERROR", "Truncated encrypted frame")
        peek = source.read(1)
        if peek:
            source.seek(-1, os.SEEK_CUR)
            is_final = False
        else:
            is_final = True
        try:
            pt: bytes = decrypt_fn(
                _chunk_nonce(base_nonce, index), ct, _aad(magic, index, is_final)
            )
        except Exception:
            raise GofileError(
                "INTEGRITY_ERROR", "Decryption failed: wrong key or tampered ciphertext"
            ) from None
        plain_sha.update(pt)
        plain_bytes += len(pt)
        sink.write(pt)
        index += 1
        if is_final:
            saw_final = True

    if not saw_final:
        raise GofileError("INTEGRITY_ERROR", "Truncated encrypted stream: missing final tag")

    return {
        "envelope": magic.decode("ascii"),
        "plain_bytes": plain_bytes,
        "plain_sha256": plain_sha.hexdigest(),
        "chunks": index,
    }
