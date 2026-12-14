"""Envelope encryption: multicast roundtrip, header parsing, stream errors."""

from __future__ import annotations

import builtins
import io
import os
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import decrypt_multi, encrypt_multi, envelope


def test_envelope_multicast_roundtrip_and_errors(tmp_path: Path) -> None:
    from gofile_tool.transfers.crypto import generate_x25519_keypair

    keypair = generate_x25519_keypair()
    source = tmp_path / "plain"
    source.write_bytes(os.urandom(2 * (1 << 20) + 17))
    encrypted = tmp_path / "encrypted"
    stats = envelope.encrypt_file(
        source,
        encrypted,
        passphrases=["one", "two"],
        recipient_pubkeys=[keypair["public_key"]],
    )
    assert stats["recipients"] == 3
    info = envelope.inspect_envelope(encrypted)
    assert info["recipient_count"] == 3 and info["recipient_types"] == ["passphrase", "x25519"]
    for index, kwargs in enumerate(
        (
            {"passphrase": "one"},
            {"passphrase": "two"},
            {"private_key": keypair["private_key"]},
        )
    ):
        out = tmp_path / f"out{index}"
        assert envelope.decrypt_file(encrypted, out, **kwargs)["ok"]
        assert out.read_bytes() == source.read_bytes()
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, encrypted, passphrases=["x"])
    (tmp_path / "exists").write_bytes(b"")
    with pytest.raises(GofileError):
        envelope.decrypt_file(encrypted, tmp_path / "exists", passphrase="one")
    bad_output = tmp_path / "bad"
    with pytest.raises(GofileError):
        envelope.decrypt_file(encrypted, bad_output, passphrase="bad")
    assert not bad_output.exists()
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, tmp_path / "no-recipient")
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, tmp_path / "bad-kdf", passphrases=["x"], kdf="scrypt")
    with pytest.raises(GofileError):
        envelope.encrypt_file(
            source, tmp_path / "bad-pub", passphrases=["x"], recipient_pubkeys=["zz"]
        )
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, tmp_path / "short-pub", recipient_pubkeys=["00"])
    info_pbkdf = tmp_path / "pbkdf2"
    envelope.encrypt_file(source, info_pbkdf, passphrases=["x"], kdf="pbkdf2")
    assert envelope.decrypt_file(info_pbkdf, tmp_path / "pbkdf2-out", passphrase="x")["ok"]


def test_envelope_header_and_stream_errors(tmp_path: Path) -> None:
    with pytest.raises(GofileError):
        envelope.encrypt_stream(io.BytesIO(b""), io.BytesIO(), passphrases=[])
    header, key = envelope.build_header(passphrases=["x"])
    assert len(key) == 32 and header["recipients"]
    raw = envelope._header_bytes(header)
    assert isinstance(raw, bytes)
    assert envelope._nonce(b"12345678", 1)
    out = io.BytesIO()
    stats = envelope.encrypt_stream(io.BytesIO(b"hello"), out, passphrases=["x"])
    assert stats["plaintext_bytes"] == 5
    plain = io.BytesIO()
    assert envelope.decrypt_stream(io.BytesIO(out.getvalue()), plain, passphrase="x")["ok"]
    assert plain.getvalue() == b"hello"
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(b"BAD"))
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(envelope.MAGIC_V3 + b"\x00"))
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(envelope.MAGIC_V3 + b"\xff\xff\xff\xff"))
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(envelope.MAGIC_V3 + b"\x00\x00\x00\x02{}"))
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(envelope.MAGIC_V3 + b"\x00\x00\x00\x02{}" + b"12345678"))
    bad_header = b'{"version": 3}'
    with pytest.raises(GofileError):
        envelope.read_header(
            io.BytesIO(
                envelope.MAGIC_V3 + len(bad_header).to_bytes(4, "big") + bad_header + b"12345678"
            )
        )
    empty_recipients = b'{"version": 3, "recipients": []}'
    with pytest.raises(GofileError):
        envelope.read_header(
            io.BytesIO(
                envelope.MAGIC_V3
                + len(empty_recipients).to_bytes(4, "big")
                + empty_recipients
                + b"12345678"
            )
        )
    malformed_json = b"{"
    with pytest.raises(GofileError):
        envelope.read_header(
            io.BytesIO(
                envelope.MAGIC_V3
                + len(malformed_json).to_bytes(4, "big")
                + malformed_json
                + b"12345678"
            )
        )
    # Valid header then truncation/no final frame.
    header, key = envelope.build_header(passphrases=["x"])
    header_raw = envelope._header_bytes(header)
    prefix = envelope.MAGIC_V3 + len(header_raw).to_bytes(4, "big") + header_raw + b"12345678"
    with pytest.raises(GofileError):
        envelope.decrypt_stream(io.BytesIO(prefix), io.BytesIO(), passphrase="x")
    with pytest.raises(GofileError):
        envelope.decrypt_stream(io.BytesIO(prefix + b"\x00"), io.BytesIO(), passphrase="x")
    with pytest.raises(GofileError):
        envelope.decrypt_stream(
            io.BytesIO(prefix + b"\xff\xff\xff\xff" + b"x"), io.BytesIO(), passphrase="x"
        )
    with pytest.raises(GofileError):
        envelope.decrypt_stream(
            io.BytesIO(prefix + b"\x00\x00\x00\x02{}"), io.BytesIO(), passphrase="x"
        )
    # Frame size validation.
    bad = dict(header)
    bad["frame_bytes"] = 1
    bad_raw = envelope._header_bytes(bad)
    with pytest.raises(GofileError):
        envelope.decrypt_stream(
            io.BytesIO(envelope.MAGIC_V3 + len(bad_raw).to_bytes(4, "big") + bad_raw + b"12345678"),
            io.BytesIO(),
            passphrase="x",
        )
    # Malformed recipient entries and wrong passphrase type.
    bad_entries = dict(header)
    bad_entries["recipients"] = ["bad"]
    bad_raw = envelope._header_bytes(bad_entries)
    with pytest.raises(GofileError):
        envelope._unwrap_data_key(bad_entries, passphrase="x", private_key=None)
    with pytest.raises(GofileError):
        envelope._unwrap_data_key(
            {"recipients": [{"type": "other"}]}, passphrase=None, private_key=None
        )
    with pytest.raises(GofileError):
        envelope._unwrap(bad_entries["recipients"][0], b"0" * 32)  # type: ignore[arg-type]
    with pytest.raises(GofileError):
        envelope._unwrap({"nonce": "zz", "wrapped": "zz"}, b"0" * 32)
    with pytest.raises(GofileError):
        envelope._unwrap({"nonce": "00", "wrapped": "00"}, b"0" * 32)
    with pytest.raises(GofileError):
        envelope._passphrase_kek("x", "nope", b"0" * 16)
    # A malformed wrapped-key entry is a schema error, not a bad-password result.
    malformed = {"recipients": [{"type": "passphrase", "salt": "00", "nonce": "zz"}]}
    with pytest.raises(GofileError) as caught:
        envelope._unwrap_data_key(malformed, passphrase="x", private_key=None)
    assert caught.value.code == "SCHEMA_ERROR"
    # Authenticated final frame followed by unauthenticated bytes is rejected.
    valid = io.BytesIO()
    envelope.encrypt_stream(io.BytesIO(b"payload"), valid, passphrases=["x"])
    with pytest.raises(GofileError):
        envelope.decrypt_stream(
            io.BytesIO(valid.getvalue() + b"junk"), io.BytesIO(), passphrase="x"
        )
    with pytest.raises(GofileError):
        envelope.encrypt_stream(io.BytesIO(b"x" * 10), io.BytesIO(), passphrases=["x"], kdf="nope")


def test_envelope_file_symlink_refusal(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.write_bytes(b"data")
    target = tmp_path / "target"
    target.write_bytes(b"old")
    link = tmp_path / "link"
    link.symlink_to(target)
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, link, passphrases=["x"])
    assert target.read_bytes() == b"old"
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "missing")
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, dangling, passphrases=["x"])
    temporary = tmp_path / "temporary"
    temporary.write_bytes(b"new")
    with pytest.raises(GofileError):
        envelope._publish_output(temporary, dangling)
    existing = tmp_path / "existing"
    existing.write_bytes(b"old")
    with pytest.raises(GofileError):
        envelope._publish_output(temporary, existing)
    with pytest.raises(GofileError):
        envelope._run_file_transform(source, dangling, lambda reader, writer: {})


def test_envelope_import_and_limit_edges(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "cryptography.hazmat.primitives.ciphers":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(GofileError):
        envelope._aesgcm(b"0" * 32)
    monkeypatch.setattr(builtins, "__import__", real_import)
    with pytest.raises(GofileError):
        envelope._x25519_public_bytes("zz" * 32)
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(b"NOTGFT03"))
    monkeypatch.setattr(envelope.stream, "MAX_HEADER_BYTES", 1)
    with pytest.raises(GofileError):
        envelope.encrypt_stream(io.BytesIO(b"x"), io.BytesIO(), passphrases=["x"])
    monkeypatch.setattr(envelope.stream, "MAX_HEADER_BYTES", 1 << 20)
    monkeypatch.setattr(envelope.keys, "FRAME_BYTES", 4)
    monkeypatch.setattr(envelope.stream, "FRAME_BYTES", 4)
    monkeypatch.setattr(envelope.stream, "_FINAL_FLAG", 1)
    with pytest.raises(GofileError):
        envelope.encrypt_stream(io.BytesIO(b"abcdefgh"), io.BytesIO(), passphrases=["x"])
    monkeypatch.undo()
    source = tmp_path / "plain"
    source.write_bytes(b"roundtrip")
    enc = tmp_path / "enc"
    dec = tmp_path / "dec"
    assert encrypt_multi(source, enc, passphrases=["x"])["ok"]
    assert decrypt_multi(enc, dec, passphrase="x")["ok"]
    assert dec.read_bytes() == b"roundtrip"


def test_envelope_malformed_recipient_fields_are_schema_errors() -> None:
    import json
    import struct

    def stream(entry: dict[str, Any]) -> Any:
        header = {
            "version": 3,
            "cipher": "AES-256-GCM",
            "frame_bytes": 1 << 20,
            "kdf": {"name": "pbkdf2", "version": 1},
            "recipients": [entry],
        }
        raw = json.dumps(header, separators=(",", ":")).encode()
        payload = (
            envelope.MAGIC_V3
            + struct.pack(">I", len(raw))
            + raw
            + b"12345678"
            + struct.pack(">I", envelope._FINAL_FLAG)
        )
        return io.BytesIO(payload)

    malformed = [
        {"type": "passphrase", "kdf": "pbkdf2", "salt": "zz", "nonce": "00", "wrapped": "00"},
        {"type": "passphrase", "kdf": "pbkdf2", "salt": "00", "nonce": "00", "wrapped": "00"},
        {"type": "x25519", "salt": "zz", "ephemeral": "00", "nonce": "00", "wrapped": "00"},
        {"type": "x25519", "salt": "00" * 16, "ephemeral": "zz", "nonce": "00", "wrapped": "00"},
        {"type": "x25519", "salt": "00" * 16, "ephemeral": "00", "nonce": "00", "wrapped": "00"},
    ]
    for entry in malformed:
        with pytest.raises(GofileError) as caught:
            envelope.decrypt_stream(
                stream(entry), io.BytesIO(), passphrase="pw", private_key="11" * 32
            )
        assert caught.value.code == "SCHEMA_ERROR"
    with pytest.raises(GofileError) as caught:
        envelope._entry_bytes({}, "salt", 16)
    assert caught.value.code == "SCHEMA_ERROR"
    with pytest.raises(GofileError) as caught:
        envelope._entry_bytes({"salt": None}, "salt", 16)
    assert caught.value.code == "SCHEMA_ERROR"

    valid_header, _ = envelope.build_header(passphrases=["pw"], kdf="pbkdf2")
    for value in ("x", None, [], {}, True):
        header = dict(valid_header)
        header["frame_bytes"] = value
        raw = json.dumps(header, separators=(",", ":")).encode()
        payload = (
            envelope.MAGIC_V3
            + struct.pack(">I", len(raw))
            + raw
            + b"12345678"
            + struct.pack(">I", envelope._FINAL_FLAG)
        )
        with pytest.raises(GofileError) as caught:
            envelope.decrypt_stream(io.BytesIO(payload), io.BytesIO(), passphrase="pw")
        assert caught.value.code == "SCHEMA_ERROR"


def test_envelope_files_publish_without_os_link(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A build without hard links still publishes encrypted and decrypted files atomically."""
    monkeypatch.delattr(os, "link")
    source = tmp_path / "source"
    source.write_bytes(b"data")
    encrypted = tmp_path / "encrypted"
    envelope.encrypt_file(source, encrypted, passphrases=["x"])
    assert list(tmp_path.glob("*.tmp")) == []
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, encrypted, passphrases=["x"])
    decrypted = tmp_path / "decrypted"
    assert envelope.decrypt_file(encrypted, decrypted, passphrase="x")["ok"] is True
    assert decrypted.read_bytes() == b"data"
    assert list(tmp_path.glob("*.tmp")) == []
