"""Authenticated streaming & O(1) random-access encryption (`GFTENC01` & `GFTENC02`).

Supports:
- `GFTENC01` (PBKDF2-HMAC-SHA256 + AES-256-GCM 1 MiB framed stream, full backwards compatibility)
- `GFTENC02` (Argon2id memory-hard KDF, X25519 public-key encryption via HKDF-SHA256, and PBKDF2)
- `decrypt_range`: O(1) random-access plaintext range decryption over local files or HTTP Range
- `encrypt_filename` / `decrypt_filename`: deterministic AES-256-GCM-SIV zero-knowledge filenames
"""

import base64
import binascii
import hashlib
import importlib
import os
import secrets
import struct
from pathlib import Path
from typing import Any, BinaryIO, Callable, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.source import open_source
from gofile_tool.filesystem.store import SafeStore

MAGIC = b"GFTENC01"
MAGIC_V2 = b"GFTENC02"
ENCRYPTED_SUFFIX = ".gftenc"
FILENAME_PREFIX = "gftn_"
SALT_LEN = 16
NONCE_LEN = 12
X25519_KEY_LEN = 32
GCM_TAG_LEN = 16
FRAME_PLAIN_BYTES = 1 << 20
FULL_WIRE_FRAME = 4 + FRAME_PLAIN_BYTES + GCM_TAG_LEN

HEADER_V1_LEN = len(MAGIC) + SALT_LEN + NONCE_LEN  # 36 bytes
HEADER_V2_LEN = len(MAGIC_V2) + 1 + SALT_LEN + NONCE_LEN + X25519_KEY_LEN  # 69 bytes

MODE_PBKDF2 = 1
MODE_ARGON2ID = 2
MODE_X25519 = 3


def _crypto_aead() -> Any:
    try:
        from cryptography.hazmat.primitives.ciphers import aead
    except ImportError:
        raise GofileError(
            "INVALID_INPUT",
            "Client-side encryption requires `pip install 'gofile-tool[crypto]'`",
        ) from None
    return aead


def _require_aesgcm(key: bytes) -> Any:
    return _crypto_aead().AESGCM(key)


def _derive_key(passphrase: Optional[str], salt: bytes) -> bytes:
    if not passphrase:
        raise GofileError("INVALID_INPUT", "Encryption key/passphrase must not be empty")
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, 200_000, dklen=32)


def _derive_argon2id_key(passphrase: Optional[str], salt: bytes) -> bytes:
    if not passphrase:
        raise GofileError("INVALID_INPUT", "Encryption key/passphrase must not be empty")
    _crypto_aead()
    try:
        argon2_mod = importlib.import_module("cryptography.hazmat.primitives.kdf.argon2")
    except ImportError:
        raise GofileError(
            "INVALID_INPUT",
            "GFTENC02 Argon2id requires `cryptography>=44`; "
            "upgrade with `pip install -U 'gofile-tool[crypto]'`",
        ) from None
    kdf = argon2_mod.Argon2id(
        salt=salt,
        length=32,
        iterations=2,
        lanes=2,
        memory_cost=65536,
    )
    res: bytes = kdf.derive(passphrase.encode("utf-8"))
    return res


def _decode_x25519_hex(hex_str: str, label: str) -> bytes:
    cleaned = hex_str.strip()
    if len(cleaned) != 64:
        raise GofileError(
            "INVALID_INPUT", f"Invalid {label}: expected 64 hex characters (32 bytes)"
        )
    try:
        return binascii.unhexlify(cleaned)
    except (binascii.Error, ValueError):
        raise GofileError("INVALID_INPUT", f"Invalid {label}: malformed hexadecimal") from None


def generate_x25519_keypair() -> dict[str, str]:
    """Generate a 32-byte X25519 public/private encryption keypair encoded as hex strings."""
    _crypto_aead()
    x_mod = importlib.import_module("cryptography.hazmat.primitives.asymmetric.x25519")
    ser = importlib.import_module("cryptography.hazmat.primitives.serialization")
    priv = x_mod.X25519PrivateKey.generate()
    pub = priv.public_key()
    priv_raw: bytes = priv.private_bytes(
        encoding=ser.Encoding.Raw,
        format=ser.PrivateFormat.Raw,
        encryption_algorithm=ser.NoEncryption(),
    )
    pub_raw: bytes = pub.public_bytes(
        encoding=ser.Encoding.Raw,
        format=ser.PublicFormat.Raw,
    )
    return {
        "algorithm": "x25519",
        "private_key": priv_raw.hex(),
        "public_key": pub_raw.hex(),
    }


def _x25519_encapsulate(recipient_pubkey_hex: str, salt: bytes) -> tuple[bytes, bytes]:
    _crypto_aead()
    x_mod = importlib.import_module("cryptography.hazmat.primitives.asymmetric.x25519")
    ser = importlib.import_module("cryptography.hazmat.primitives.serialization")
    hashes_mod = importlib.import_module("cryptography.hazmat.primitives.hashes")
    hkdf_mod = importlib.import_module("cryptography.hazmat.primitives.kdf.hkdf")

    peer_bytes = _decode_x25519_hex(recipient_pubkey_hex, "X25519 recipient public key")
    peer_pub = x_mod.X25519PublicKey.from_public_bytes(peer_bytes)
    eph_priv = x_mod.X25519PrivateKey.generate()
    eph_pub_bytes: bytes = eph_priv.public_key().public_bytes(
        encoding=ser.Encoding.Raw, format=ser.PublicFormat.Raw
    )
    shared = eph_priv.exchange(peer_pub)
    hkdf = hkdf_mod.HKDF(
        algorithm=hashes_mod.SHA256(),
        length=32,
        salt=salt,
        info=MAGIC_V2 + eph_pub_bytes + peer_bytes,
    )
    key: bytes = hkdf.derive(shared)
    return key, eph_pub_bytes


def _x25519_decapsulate(private_key_hex: str, eph_pub_bytes: bytes, salt: bytes) -> bytes:
    _crypto_aead()
    x_mod = importlib.import_module("cryptography.hazmat.primitives.asymmetric.x25519")
    ser = importlib.import_module("cryptography.hazmat.primitives.serialization")
    hashes_mod = importlib.import_module("cryptography.hazmat.primitives.hashes")
    hkdf_mod = importlib.import_module("cryptography.hazmat.primitives.kdf.hkdf")

    priv_bytes = _decode_x25519_hex(private_key_hex, "X25519 private key")
    priv = x_mod.X25519PrivateKey.from_private_bytes(priv_bytes)
    my_pub_bytes: bytes = priv.public_key().public_bytes(
        encoding=ser.Encoding.Raw, format=ser.PublicFormat.Raw
    )
    eph_pub = x_mod.X25519PublicKey.from_public_bytes(eph_pub_bytes)
    shared = priv.exchange(eph_pub)
    hkdf = hkdf_mod.HKDF(
        algorithm=hashes_mod.SHA256(),
        length=32,
        salt=salt,
        info=MAGIC_V2 + eph_pub_bytes + my_pub_bytes,
    )
    key: bytes = hkdf.derive(shared)
    return key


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


def decrypt_range(
    read_at: Callable[[int, int], bytes],
    cipher_size: int,
    offset: int,
    length: int,
    *,
    passphrase: Optional[str] = None,
    private_key: Optional[str] = None,
) -> bytes:
    """O(1) random-access AEAD decryption of `[offset, offset + length)` in plaintext space.

    `read_at(cipher_offset, byte_count)` may read from a local file descriptor (`os.pread`)
    or fetch an exact remote `HTTP Range` slice without downloading the entire file.
    """
    if offset < 0 or length < 0:
        raise GofileError("INVALID_INPUT", "Decryption offset and length must be non-negative")
    head = read_at(0, min(HEADER_V2_LEN, cipher_size))
    magic, base_nonce, aesgcm, header_len = _parse_header_bytes(
        head, passphrase=passphrase, private_key=private_key
    )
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


def encrypt_filename(name: str, passphrase: str, *, context: str = "") -> str:
    """Deterministic zero-knowledge filename encryption via AES-256-GCM-SIV."""
    if not name or "/" in name or "\\" in name or "\0" in name:
        raise GofileError(
            "INVALID_INPUT", f"Invalid single path component for encryption: {name!r}"
        )
    aead_mod = _crypto_aead()
    salt = hashlib.sha256(b"GFTNAME-SALT-V1:" + context.encode("utf-8")).digest()[:16]
    key = _derive_key(passphrase, salt)
    nonce = hashlib.sha256(b"GFTNAME-NONCE-V1:" + key + context.encode("utf-8")).digest()[:12]
    siv = aead_mod.AESGCMSIV(key)
    ct: bytes = siv.encrypt(nonce, name.encode("utf-8"), context.encode("utf-8"))
    encoded = base64.urlsafe_b64encode(ct).decode("ascii").rstrip("=")
    return FILENAME_PREFIX + encoded


def decrypt_filename(enc_name: str, passphrase: str, *, context: str = "") -> str:
    """Decrypt a `gftn_...` filename produced by `encrypt_filename`."""
    if not enc_name.startswith(FILENAME_PREFIX):
        raise GofileError("INVALID_INPUT", f"Filename does not carry {FILENAME_PREFIX!r} prefix")
    b64 = enc_name[len(FILENAME_PREFIX) :]
    pad = "=" * ((4 - len(b64) % 4) % 4)
    try:
        ct = base64.urlsafe_b64decode(b64 + pad)
    except (binascii.Error, ValueError):
        raise GofileError("INTEGRITY_ERROR", "Malformed base64 in encrypted filename") from None
    aead_mod = _crypto_aead()
    salt = hashlib.sha256(b"GFTNAME-SALT-V1:" + context.encode("utf-8")).digest()[:16]
    key = _derive_key(passphrase, salt)
    nonce = hashlib.sha256(b"GFTNAME-NONCE-V1:" + key + context.encode("utf-8")).digest()[:12]
    siv = aead_mod.AESGCMSIV(key)
    try:
        pt: bytes = siv.decrypt(nonce, ct, context.encode("utf-8"))
    except Exception:
        raise GofileError(
            "INTEGRITY_ERROR", "Filename decryption failed: wrong key or context"
        ) from None
    return pt.decode("utf-8")


def encrypt_file(
    source_path: Union[str, os.PathLike[str]],
    dest_path: Union[str, os.PathLike[str]],
    passphrase: Optional[str] = None,
    *,
    kdf: str = "pbkdf2",
    recipient_pubkey: Optional[str] = None,
) -> dict[str, object]:
    """Encrypt `source_path` atomically to `dest_path`."""
    dst = Path(dest_path).resolve()
    if dst.exists():
        raise GofileError("COLLISION", f"Destination already exists: {dst}")
    with open_source(source_path) as src, SafeStore(dst.parent, {"name": dst.name}) as store:
        with store.open(".part", "wb") as out:
            stats = encrypt_stream(src, out, passphrase, kdf=kdf, recipient_pubkey=recipient_pubkey)
            out.flush()
            os.fsync(out.fileno())
        store.commit()
    return {"source": str(source_path), "output": str(dst), **stats}


def decrypt_file(
    source_path: Union[str, os.PathLike[str]],
    dest_path: Union[str, os.PathLike[str]],
    passphrase: Optional[str] = None,
    *,
    private_key: Optional[str] = None,
) -> dict[str, object]:
    """Decrypt `source_path` atomically to `dest_path`."""
    dst = Path(dest_path).resolve()
    if dst.exists():
        raise GofileError("COLLISION", f"Destination already exists: {dst}")
    with open_source(source_path) as src, SafeStore(dst.parent, {"name": dst.name}) as store:
        with store.open(".part", "wb") as out:
            stats = decrypt_stream(src, out, passphrase, private_key=private_key)
            out.flush()
            os.fsync(out.fileno())
        store.commit()
    return {"source": str(source_path), "output": str(dst), **stats}
