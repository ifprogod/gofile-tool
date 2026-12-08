"""Streaming GFTENC01 encryption: roundtrip and tamper detection."""

import os
from pathlib import Path

import pytest

from gofile_tool import GofileError
from gofile_tool.cli.engine import run as cli_run
from gofile_tool.transfers.crypto import decrypt_file


def test_streaming_crypto_encrypt_decrypt_and_tamper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = tmp_path / "secret.bin"
    raw = os.urandom(2 * 1024 * 1024 + 777)  # 2+ MiB across 3 chunks
    plain.write_bytes(raw)
    enc = tmp_path / "secret.bin.gftenc"
    dec = tmp_path / "secret.restored.bin"

    monkeypatch.setenv("TEST_GFT_KEY", "correct-horse-battery-staple")
    env1, rc1, _ = cli_run(
        ["encrypt", str(plain), "-o", str(enc), "--key-env", "TEST_GFT_KEY", "--json"]
    )
    assert rc1 == 0 and env1["data"]["chunks"] == 3

    env2, rc2, _ = cli_run(
        ["decrypt", str(enc), "-o", str(dec), "--key-env", "TEST_GFT_KEY", "--json"]
    )
    assert rc2 == 0 and dec.read_bytes() == raw

    # Wrong key rejected
    with pytest.raises(GofileError, match="wrong key or tampered"):
        decrypt_file(enc, tmp_path / "bad1.bin", "wrong-key")

    # Bit-flip rejected
    tampered = tmp_path / "tampered.gftenc"
    buf = bytearray(enc.read_bytes())
    buf[-10] ^= 0xFF
    tampered.write_bytes(bytes(buf))
    with pytest.raises(GofileError, match="wrong key or tampered"):
        decrypt_file(tampered, tmp_path / "bad2.bin", "correct-horse-battery-staple")
