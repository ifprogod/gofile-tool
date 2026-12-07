"""KDF-versioned multi-recipient encryption envelope (``GFTENC03``).

The payload is encrypted once with a random 256-bit data key.  The data key is
wrapped independently for every passphrase and X25519 recipient, so adding a
recipient never re-encrypts the payload and one compromised recipient does not
reveal another recipient's wrapping key.  GFTENC01/GFTENC02 remain unchanged.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import os
import secrets
import struct
import tempfile
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterable, Optional, cast

from gofile_tool.errors import GofileError
from gofile_tool.transfers.crypto import (
    MAGIC_V2,
    _derive_argon2id_key,
    _derive_key,
    _x25519_decapsulate,
)

MAGIC_V3 = b"GFTENC03"
ENVELOPE_VERSION = 3
FRAME_BYTES = 1 << 20
MAX_HEADER_BYTES = 1 << 20
_WRAP_AAD = b"gftenc03-wrap"
_FINAL_FLAG = 0x80000000


def _aesgcm(key: bytes) -> Any:
    try:
        from cryptography.hazmat.primitives.ciphers import aead
    except ImportError:
        raise GofileError(
            "INVALID_INPUT", "GFTENC03 requires `pip install 'gofile-tool[crypto]'`"
        ) from None
    return aead.AESGCM(key)


def _x25519_public_bytes(public_hex: str) -> bytes:
    cleaned = public_hex.strip()
    if len(cleaned) != 64:
        raise GofileError("INVALID_INPUT", "X25519 recipient public key must be 64 hex chars")
    try:
        raw = bytes.fromhex(cleaned)
    except ValueError:
        raise GofileError("INVALID_INPUT", "X25519 recipient public key is not hex") from None
    x_mod = importlib.import_module("cryptography.hazmat.primitives.asymmetric.x25519")
    return cast(bytes, x_mod.X25519PublicKey.from_public_bytes(raw).public_bytes_raw())


def _x25519_sender_kek(ephemeral: Any, recipient_public: Any, salt: bytes) -> bytes:
    """Derive the same wrapping key as crypto._x25519_decapsulate on the recipient."""
    hkdf_mod = importlib.import_module("cryptography.hazmat.primitives.kdf.hkdf")
    hashes = importlib.import_module("cryptography.hazmat.primitives.hashes")
    eph_public = ephemeral.public_key().public_bytes_raw()
    recipient_raw = recipient_public.public_bytes_raw()
    shared = ephemeral.exchange(recipient_public)
    derived: bytes = hkdf_mod.HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        info=MAGIC_V2 + eph_public + recipient_raw,
    ).derive(shared)
    return derived


def _wrap(data_key: bytes, kek: bytes) -> dict[str, str]:
    nonce = secrets.token_bytes(12)
    wrapped = _aesgcm(kek).encrypt(nonce, data_key, _WRAP_AAD)
    return {"nonce": nonce.hex(), "wrapped": wrapped.hex()}


def _unwrap(entry: dict[str, Any], kek: bytes) -> bytes:
    if not isinstance(entry, dict):
        raise GofileError("SCHEMA_ERROR", "Malformed wrapped-key entry")
    try:
        nonce = bytes.fromhex(str(entry["nonce"]))
        wrapped = bytes.fromhex(str(entry["wrapped"]))
    except (KeyError, TypeError, ValueError):
        raise GofileError("SCHEMA_ERROR", "Malformed wrapped-key entry") from None
    try:
        plaintext: bytes = _aesgcm(kek).decrypt(nonce, wrapped, _WRAP_AAD)
        return plaintext
    except Exception:
        raise GofileError("AUTH_REQUIRED", "Recipient could not unwrap the data key") from None


def _passphrase_kek(passphrase: str, kdf: str, salt: bytes) -> bytes:
    if kdf == "argon2id":
        return _derive_argon2id_key(passphrase, salt)
    if kdf == "pbkdf2":
        return _derive_key(passphrase, salt)
    raise GofileError("INVALID_INPUT", f"Unsupported envelope KDF: {kdf!r}")


def build_header(
    *,
    passphrases: Iterable[str] = (),
    recipient_pubkeys: Iterable[str] = (),
    kdf: str = "argon2id",
) -> tuple[dict[str, Any], bytes]:
    """Create a v3 header and return it together with the random payload key."""
    if kdf not in ("argon2id", "pbkdf2"):
        raise GofileError("INVALID_INPUT", f"Unsupported envelope KDF: {kdf!r}")
    passphrase_list = [item for item in passphrases if item]
    recipient_list = [item for item in recipient_pubkeys if item]
    if not passphrase_list and not recipient_list:
        raise GofileError("INVALID_INPUT", "GFTENC03 needs at least one recipient")
    data_key = secrets.token_bytes(32)
    recipients: list[dict[str, Any]] = []
    for passphrase in passphrase_list:
        salt = secrets.token_bytes(16)
        recipients.append(
            {
                "type": "passphrase",
                "kdf": kdf,
                "salt": salt.hex(),
                **_wrap(data_key, _passphrase_kek(passphrase, kdf, salt)),
            }
        )
    for public_hex in recipient_list:
        x_mod = importlib.import_module("cryptography.hazmat.primitives.asymmetric.x25519")
        recipient_public = x_mod.X25519PublicKey.from_public_bytes(_x25519_public_bytes(public_hex))
        ephemeral = x_mod.X25519PrivateKey.generate()
        salt = secrets.token_bytes(16)
        recipients.append(
            {
                "type": "x25519",
                "ephemeral": ephemeral.public_key().public_bytes_raw().hex(),
                "salt": salt.hex(),
                **_wrap(data_key, _x25519_sender_kek(ephemeral, recipient_public, salt)),
            }
        )
    header = {
        "version": ENVELOPE_VERSION,
        "cipher": "AES-256-GCM",
        "frame_bytes": FRAME_BYTES,
        "kdf": {"name": kdf, "version": 1},
        "recipients": recipients,
    }
    return header, data_key


def _header_bytes(header: dict[str, Any]) -> bytes:
    return json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _nonce(prefix: bytes, counter: int) -> bytes:
    return prefix + struct.pack(">I", counter)


def encrypt_stream(
    source: BinaryIO,
    destination: BinaryIO,
    *,
    passphrases: Iterable[str] = (),
    recipient_pubkeys: Iterable[str] = (),
    kdf: str = "argon2id",
) -> dict[str, Any]:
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
    header: dict[str, Any], *, passphrase: Optional[str], private_key: Optional[str]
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
    passphrase: Optional[str] = None,
    private_key: Optional[str] = None,
) -> dict[str, Any]:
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


def _temporary_output(destination: Path) -> tuple[int, Path]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
    )
    os.fchmod(descriptor, 0o600)
    return descriptor, Path(name)


def _publish_output(temporary: Path, destination: Path) -> None:
    if destination.is_symlink():
        raise GofileError("UNSAFE_PATH", f"Refusing to replace symbolic link: {destination}")
    try:
        os.link(temporary, destination, follow_symlinks=False)
    except FileExistsError:
        raise GofileError("COLLISION", f"Output file already exists: {destination}") from None
    temporary.unlink()


def _run_file_transform(
    source: Path,
    destination: Path,
    transform: Callable[[BinaryIO, BinaryIO], dict[str, Any]],
) -> dict[str, Any]:
    if destination.is_symlink():
        raise GofileError("UNSAFE_PATH", f"Refusing to replace symbolic link: {destination}")
    descriptor, temporary = _temporary_output(destination)
    try:
        with open(source, "rb") as reader, os.fdopen(descriptor, "wb") as writer:
            result = transform(reader, writer)
            writer.flush()
            os.fsync(writer.fileno())
        _publish_output(temporary, destination)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()
        raise
    return result


def encrypt_file(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    passphrases: Iterable[str] = (),
    recipient_pubkeys: Iterable[str] = (),
    kdf: str = "argon2id",
) -> dict[str, Any]:
    src = Path(source)
    dst = Path(destination)
    if dst.exists():
        raise GofileError("COLLISION", f"Output file already exists: {dst}")

    def transform(reader: BinaryIO, writer: BinaryIO) -> dict[str, Any]:
        return encrypt_stream(
            reader,
            writer,
            passphrases=passphrases,
            recipient_pubkeys=recipient_pubkeys,
            kdf=kdf,
        )

    return _run_file_transform(src, dst, transform)


def decrypt_file(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    passphrase: Optional[str] = None,
    private_key: Optional[str] = None,
) -> dict[str, Any]:
    src = Path(source)
    dst = Path(destination)
    if dst.exists():
        raise GofileError("COLLISION", f"Output file already exists: {dst}")

    def transform(reader: BinaryIO, writer: BinaryIO) -> dict[str, Any]:
        return decrypt_stream(reader, writer, passphrase=passphrase, private_key=private_key)

    return _run_file_transform(src, dst, transform)


def inspect_envelope(source: str | os.PathLike[str]) -> dict[str, Any]:
    with open(source, "rb") as reader:
        header, _nonce_prefix, _aad = read_header(reader)
    return {
        "version": header["version"],
        "cipher": header.get("cipher"),
        "kdf": header.get("kdf"),
        "recipient_count": len(header["recipients"]),
        "recipient_types": sorted(
            {str(entry.get("type")) for entry in header["recipients"] if isinstance(entry, dict)}
        ),
    }
