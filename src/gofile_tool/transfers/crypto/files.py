"""Whole-file and filename encryption helpers."""

import base64
import binascii
import hashlib
import os
from pathlib import Path
from typing import Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.source import open_source
from gofile_tool.filesystem.store import SafeStore

from .keys import _crypto_aead, _derive_key
from .stream import decrypt_stream, encrypt_stream

FILENAME_PREFIX = "gftn_"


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
