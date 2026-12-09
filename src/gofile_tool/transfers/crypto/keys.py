"""Key derivation (PBKDF2, Argon2id) and X25519 key agreement."""

import binascii
import hashlib
import importlib
from typing import Any, Optional

from gofile_tool.errors import GofileError

from .common import MAGIC_V2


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
