"""Envelope header construction, key wrapping, and nonce derivation."""

from __future__ import annotations

import importlib
import json
import secrets
import struct
from collections.abc import Iterable
from typing import Any, cast

from gofile_tool.errors import GofileError
from gofile_tool.transfers.crypto import MAGIC_V2, _derive_argon2id_key, _derive_key

from .common import ENVELOPE_VERSION, FRAME_BYTES

_WRAP_AAD = b"gftenc03-wrap"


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
