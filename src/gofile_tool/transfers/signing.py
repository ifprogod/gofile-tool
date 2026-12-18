"""Ed25519 detached and embedded manifest signing and verification.

Used for `.gftpack.json` manifests, backup snapshots, and release descriptors, including when they
pass through untrusted storage relays.
"""

import binascii
import importlib
import json
from collections.abc import Mapping
from typing import Any

from gofile_tool.errors import GofileError

SIGNATURE_FIELD = "gft_signature"
SIGN_ALG = "ed25519-sha256-canonical-v1"
_ENVELOPE_FIELDS = frozenset({"alg", "public_key", "signature"})


def _ed25519_module() -> Any:
    try:
        return importlib.import_module("cryptography.hazmat.primitives.asymmetric.ed25519")
    except ImportError:
        raise GofileError(
            "INVALID_INPUT",
            "Ed25519 signing requires `pip install 'gofile-tool[crypto]'`",
        ) from None


def _serialization_module() -> Any:
    return importlib.import_module("cryptography.hazmat.primitives.serialization")


def _canonical_json_bytes(payload: Mapping[str, Any]) -> bytes:
    clean = {k: v for k, v in payload.items() if k != SIGNATURE_FIELD}
    return json.dumps(clean, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def _decode_hex_key(hex_str: str, label: str) -> bytes:
    cleaned = hex_str.strip()
    if len(cleaned) != 64:
        raise GofileError(
            "INVALID_INPUT", f"Invalid {label}: expected 64 hex characters (32 bytes)"
        )
    try:
        return binascii.unhexlify(cleaned)
    except (binascii.Error, ValueError):
        raise GofileError("INVALID_INPUT", f"Invalid {label}: malformed hexadecimal") from None


def generate_ed25519_keypair() -> dict[str, str]:
    """Generate a fresh 32-byte Ed25519 signing keypair encoded as hex strings."""
    ed = _ed25519_module()
    ser = _serialization_module()
    priv = ed.Ed25519PrivateKey.generate()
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
        "algorithm": "ed25519",
        "private_key": priv_raw.hex(),
        "public_key": pub_raw.hex(),
    }


def sign_bytes(message: bytes, private_key_hex: str) -> str:
    """Sign raw `message` bytes with an Ed25519 private key; return the hex signature."""
    ed = _ed25519_module()
    priv_bytes = _decode_hex_key(private_key_hex, "Ed25519 private key")
    priv = ed.Ed25519PrivateKey.from_private_bytes(priv_bytes)
    signature: bytes = priv.sign(message)
    return signature.hex()


def verify_bytes(message: bytes, signature_hex: str, public_key_hex: str) -> bool:
    """Return whether `signature_hex` authenticates `message` under `public_key_hex`.

    Malformed key material raises `INVALID_INPUT`; a wrong or malformed signature simply
    returns `False` so callers can report a verification failure per record.
    """
    ed = _ed25519_module()
    pub_bytes = _decode_hex_key(public_key_hex, "Ed25519 public key")
    try:
        sig_bytes = binascii.unhexlify(signature_hex.strip())
    except (binascii.Error, ValueError):
        return False
    if len(sig_bytes) != 64:
        return False
    pub = ed.Ed25519PublicKey.from_public_bytes(pub_bytes)
    try:
        pub.verify(sig_bytes, message)
    except Exception:
        return False
    return True


def sign_manifest(payload: Mapping[str, Any], private_key_hex: str) -> dict[str, Any]:
    """Return a copy of `payload` containing an embedded `gft_signature` envelope."""
    ed = _ed25519_module()
    ser = _serialization_module()
    priv_bytes = _decode_hex_key(private_key_hex, "Ed25519 private key")
    priv = ed.Ed25519PrivateKey.from_private_bytes(priv_bytes)
    pub_bytes: bytes = priv.public_key().public_bytes(
        encoding=ser.Encoding.Raw,
        format=ser.PublicFormat.Raw,
    )
    msg = _canonical_json_bytes(payload)
    sig: bytes = priv.sign(msg)
    signed = dict(payload)
    signed[SIGNATURE_FIELD] = {
        "alg": SIGN_ALG,
        "public_key": pub_bytes.hex(),
        "signature": sig.hex(),
    }
    return signed


def verify_manifest(payload: Mapping[str, Any], expected_public_key_hex: str) -> dict[str, Any]:
    """Verify `payload['gft_signature']` against `expected_public_key_hex`; raise on tamper."""
    ed = _ed25519_module()
    expected_pub_bytes = _decode_hex_key(expected_public_key_hex, "Ed25519 public key")
    env = payload.get(SIGNATURE_FIELD)
    if not isinstance(env, Mapping) or env.get("alg") != SIGN_ALG:
        raise GofileError("INTEGRITY_ERROR", "Manifest is missing a valid gft_signature envelope")
    if set(env) - _ENVELOPE_FIELDS:
        # The envelope is excluded from the signed bytes, so unsigned extra keys could
        # otherwise ride along (e.g. a misleading `algorithm: none`) without detection.
        raise GofileError("INTEGRITY_ERROR", "Unexpected fields in gft_signature envelope")
    sig_hex = env.get("signature")
    embedded_pub_hex = env.get("public_key")
    if not isinstance(sig_hex, str) or len(sig_hex) != 128 or not isinstance(embedded_pub_hex, str):
        raise GofileError("INTEGRITY_ERROR", "Malformed signature fields in manifest")
    embedded_pub_bytes = _decode_hex_key(embedded_pub_hex, "embedded Ed25519 public key")
    if embedded_pub_bytes != expected_pub_bytes:
        raise GofileError("INTEGRITY_ERROR", "Manifest public key does not match trusted signer")
    try:
        sig_bytes = binascii.unhexlify(sig_hex)
    except (binascii.Error, ValueError):
        raise GofileError("INTEGRITY_ERROR", "Malformed Ed25519 signature hex") from None
    pub = ed.Ed25519PublicKey.from_public_bytes(expected_pub_bytes)
    msg = _canonical_json_bytes(payload)
    try:
        pub.verify(sig_bytes, msg)
    except Exception:
        raise GofileError("INTEGRITY_ERROR", "Ed25519 signature verification failed") from None
    return {"verified": True, "algorithm": SIGN_ALG, "public_key": expected_pub_bytes.hex()}
