"""Streaming crypto boundaries: missing dependency, frame errors, file collisions."""

from __future__ import annotations

import builtins
import io
import struct
from pathlib import Path
from typing import Any

import pytest

import gofile_tool.transfers.crypto as crypto_mod
from gofile_tool import GofileError
from gofile_tool.transfers.crypto import (
    MAGIC,
    NONCE_LEN,
    SALT_LEN,
    decrypt_file,
    decrypt_stream,
    encrypt_file,
    encrypt_stream,
)


def test_crypto_missing_dependency_has_an_actionable_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(GofileError):
        encrypt_stream(io.BytesIO(b"x"), io.BytesIO(), "")

    # Simulate missing cryptography dependency:
    real_import = builtins.__import__

    def deny_crypto(name: str, *a: Any, **k: Any) -> Any:
        if name.startswith("cryptography"):
            raise ImportError("no cryptography")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", deny_crypto)
    with pytest.raises(GofileError) as ie2:
        crypto_mod._require_aesgcm(b"0" * 32)
    assert ie2.value.code == "INVALID_INPUT"
    monkeypatch.undo()


def test_crypto_stream_frame_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    # Multi-chunk stream (> FRAME_PLAIN_BYTES) + decrypt error cases:
    monkeypatch.setattr(crypto_mod.ranges, "FRAME_PLAIN_BYTES", 8)
    monkeypatch.setattr(crypto_mod.stream, "FRAME_PLAIN_BYTES", 8)
    sink = io.BytesIO()
    encrypt_stream(io.BytesIO(b"0123456789abcdef!"), sink, "pw")
    valid_ct = sink.getvalue()
    out = io.BytesIO()
    stats = decrypt_stream(io.BytesIO(valid_ct), out, "pw")
    assert out.getvalue() == b"0123456789abcdef!"
    assert stats["chunks"] == 3

    # Bad magic:
    with pytest.raises(GofileError):
        decrypt_stream(io.BytesIO(b"BAD"), io.BytesIO(), "pw")
    # Header only (missing final tag):
    hdr_len = len(MAGIC) + SALT_LEN + NONCE_LEN
    with pytest.raises(GofileError):
        decrypt_stream(io.BytesIO(valid_ct[:hdr_len]), io.BytesIO(), "pw")
    # Partial 2-byte frame length:
    with pytest.raises(GofileError):
        decrypt_stream(io.BytesIO(valid_ct[:hdr_len] + b"\x00\x01"), io.BytesIO(), "pw")
    # Invalid ct_len < 16:
    with pytest.raises(GofileError):
        decrypt_stream(
            io.BytesIO(valid_ct[:hdr_len] + struct.pack(">I", 4) + b"abcd"), io.BytesIO(), "pw"
        )
    # Truncated ciphertext frame:
    with pytest.raises(GofileError):
        decrypt_stream(
            io.BytesIO(valid_ct[:hdr_len] + struct.pack(">I", 20) + b"short"), io.BytesIO(), "pw"
        )
    monkeypatch.undo()


def test_crypto_file_collisions_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # encrypt_file & decrypt_file collisions:
    src = tmp_path / "plain.txt"
    src.write_bytes(b"abc")
    existing = tmp_path / "exists.out"
    existing.write_bytes(b"occupied")
    with pytest.raises(GofileError) as ce1:
        encrypt_file(src, existing, "pw")
    assert ce1.value.code == "COLLISION"
    with pytest.raises(GofileError) as ce2:
        decrypt_file(src, existing, "pw")
    assert ce2.value.code == "COLLISION"
