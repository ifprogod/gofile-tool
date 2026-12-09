"""Regression tests: every crypto header byte is authenticated, and signatures are strict."""

from __future__ import annotations

import hashlib
import io
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import crypto, signing

PAYLOAD = b"header tamper regression payload" * 3


def _encrypt(**kwargs: Any) -> bytes:
    out = io.BytesIO()
    crypto.encrypt_stream(io.BytesIO(PAYLOAD), out, "correct horse", **kwargs)
    return out.getvalue()


def _decrypt(blob: bytes, **kwargs: Any) -> bytes:
    out = io.BytesIO()
    crypto.decrypt_stream(io.BytesIO(blob), out, "correct horse", **kwargs)
    return out.getvalue()


def _flip(blob: bytes, index: int) -> bytes:
    mutated = bytearray(blob)
    mutated[index] ^= 0x01
    return bytes(mutated)


@pytest.fixture(autouse=True)
def _fast_argon2(monkeypatch: pytest.MonkeyPatch) -> None:
    # The header-binding property must not depend on the KDF cost; a deterministic
    # stand-in keeps the per-byte tamper sweep fast without weakening the assertions.
    monkeypatch.setattr(
        crypto.stream,
        "_derive_argon2id_key",
        lambda passphrase, salt: hashlib.sha256(salt + (passphrase or "").encode()).digest(),
    )


def test_every_v1_header_byte_is_authenticated() -> None:
    blob = _encrypt(kdf="pbkdf2")
    assert blob[: len(crypto.MAGIC)] == crypto.MAGIC
    assert _decrypt(blob) == PAYLOAD
    for index in range(crypto.HEADER_V1_LEN):
        with pytest.raises(GofileError) as exc:
            _decrypt(_flip(blob, index))
        assert exc.value.code in ("INTEGRITY_ERROR", "INVALID_INPUT"), index


def test_every_v2_passphrase_header_byte_is_authenticated() -> None:
    blob = _encrypt(kdf="argon2id")
    assert blob[: len(crypto.MAGIC_V2)] == crypto.MAGIC_V2
    assert blob[len(crypto.MAGIC_V2)] == crypto.MODE_ARGON2ID
    assert blob[37:69] == bytes(crypto.X25519_KEY_LEN)
    assert _decrypt(blob) == PAYLOAD

    eph_start = len(crypto.MAGIC_V2) + 1 + crypto.SALT_LEN + crypto.NONCE_LEN
    for index in range(crypto.HEADER_V2_LEN):
        with pytest.raises(GofileError) as exc:
            _decrypt(_flip(blob, index))
        assert exc.value.code in ("INTEGRITY_ERROR", "INVALID_INPUT"), index
        if eph_start <= index < crypto.HEADER_V2_LEN:
            assert "unexpected ephemeral public key" in str(exc.value), index

    # The exact offsets reported by the audit (bit flips at 40 and 68).
    for index in (40, 68):
        with pytest.raises(GofileError, match="unexpected ephemeral public key"):
            _decrypt(_flip(blob, index))
        with pytest.raises(GofileError, match="unexpected ephemeral public key"):
            crypto.decrypt_range(
                lambda off, n: _flip(blob, index)[off : off + n],
                len(blob),
                0,
                10,
                passphrase="correct horse",
            )


def test_every_v2_x25519_header_byte_is_authenticated() -> None:
    kp = crypto.generate_x25519_keypair()
    blob = _encrypt(recipient_pubkey=kp["public_key"])
    assert blob[len(crypto.MAGIC_V2)] == crypto.MODE_X25519
    assert _decrypt(blob, private_key=kp["private_key"]) == PAYLOAD
    for index in range(crypto.HEADER_V2_LEN):
        with pytest.raises(GofileError) as exc:
            _decrypt(_flip(blob, index), private_key=kp["private_key"])
        assert exc.value.code in ("INTEGRITY_ERROR", "INVALID_INPUT"), index


def test_v2_pbkdf2_mode_header_is_canonical() -> None:
    salt = b"s" * crypto.SALT_LEN
    nonce = b"n" * crypto.NONCE_LEN
    head = crypto.MAGIC_V2 + bytes([crypto.MODE_PBKDF2]) + salt + nonce
    assert crypto._parse_header_bytes(head + bytes(32), passphrase="pw")[3] == (
        crypto.HEADER_V2_LEN
    )
    for bad in (b"\x01" + bytes(31), bytes(31) + b"\x80"):
        with pytest.raises(GofileError, match="unexpected ephemeral public key"):
            crypto._parse_header_bytes(head + bad, passphrase="pw")


def test_verify_sig_rejects_none_algorithm_and_unsigned_envelope_fields() -> None:
    kp = signing.generate_ed25519_keypair()
    doc = {"version": 2, "name": "bundle.iso"}
    signed = signing.sign_manifest(doc, kp["private_key"])
    assert signing.verify_manifest(signed, kp["public_key"])["verified"] is True

    for alg in ("none", "None", "ed25519", "", None, 1):
        tampered = {
            **signed,
            signing.SIGNATURE_FIELD: {**signed[signing.SIGNATURE_FIELD], "alg": alg},
        }
        with pytest.raises(GofileError) as exc:
            signing.verify_manifest(tampered, kp["public_key"])
        assert exc.value.code == "INTEGRITY_ERROR"

    # An unsigned extra key inside the envelope must not ride along either.
    extra = {
        **signed,
        signing.SIGNATURE_FIELD: {**signed[signing.SIGNATURE_FIELD], "algorithm": "none"},
    }
    with pytest.raises(GofileError, match="Unexpected fields"):
        signing.verify_manifest(extra, kp["public_key"])
