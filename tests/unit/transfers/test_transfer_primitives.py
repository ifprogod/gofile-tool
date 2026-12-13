"""Tests for the `erasure`, `aimd`, `hash_cache`, `signing`, `keyring_store`, and `crypto`
(GFTENC02) primitives.
"""

from __future__ import annotations

import io
import os
import struct
import threading
import time
from pathlib import Path

import pytest

from gofile_tool.authentication import keyring_store
from gofile_tool.errors import GofileError
from gofile_tool.transfers import crypto, erasure, signing
from gofile_tool.transfers.aimd import AIMDController
from gofile_tool.transfers.hash_cache import LocalHashCache


def test_erasure_gf_and_matrix_edges() -> None:
    assert erasure.gf_mul(0, 77) == 0
    assert erasure.gf_mul(77, 0) == 0
    assert erasure.gf_mul(3, erasure.gf_inv(3)) == 1
    with pytest.raises(GofileError, match="division by zero"):
        erasure.gf_inv(0)
    assert erasure._xor_bytes(b"", b"") == b""
    assert erasure._xor_bytes(b"\xaa\x55", b"\x0f\xf0") == b"\xa5\xa5"

    # Matrix inversion with row swap & singular rejection
    swapped = [[0, 1], [1, 0]]
    inv = erasure._invert_matrix(swapped)
    assert inv == [[0, 1], [1, 0]]
    with pytest.raises(GofileError, match="Singular"):
        erasure._invert_matrix([[1, 1], [1, 1]])

    # Linear combination with 0, 1, and >1 coefficients
    lc = erasure._linear_combination([b"\x01\x02", b"\x03\x04", b"\x05\x06"], [0, 1, 2], 2)
    assert len(lc) == 2


def test_erasure_encode_and_reconstruct_all_paths() -> None:
    d0 = b"A" * 1024
    d1 = b"B" * 1024
    d2 = b"C" * 1024
    d3 = b"D" * 1024
    parity = erasure.rs_encode([d0, d1, d2, d3], 2)
    assert len(parity) == 2

    # Fast path: all data shards intact
    full: list[bytes | None] = [d0, d1, d2, d3, parity[0], parity[1]]
    assert erasure.rs_reconstruct(full, 4, 2) == [d0, d1, d2, d3]

    # Erase 2 data shards -> heal from parity
    damaged: list[bytes | None] = [None, d1, None, d3, parity[0], parity[1]]
    assert erasure.rs_reconstruct(damaged, 4, 2) == [d0, d1, d2, d3]

    # Validation errors
    with pytest.raises(GofileError, match="Invalid Reed-Solomon shard counts"):
        erasure.rs_encode([], 1)
    with pytest.raises(GofileError, match="Invalid Reed-Solomon shard counts"):
        erasure.rs_encode([b"x"], True)  # type: ignore[arg-type]
    with pytest.raises(GofileError, match="equal byte size"):
        erasure.rs_encode([b"abc", b"ab"], 1)
    with pytest.raises(GofileError, match="length does not match"):
        erasure.rs_reconstruct([d0], 2, 1)
    with pytest.raises(GofileError, match="Insufficient intact shards"):
        erasure.rs_reconstruct([None, None, None, d3, parity[0], None], 4, 2)
    with pytest.raises(GofileError, match="mismatched sizes"):
        erasure.rs_reconstruct([b"short", d1, d2, d3, parity[0], parity[1]], 4, 2)


def test_aimd_controller_concurrency_and_bounds() -> None:
    with pytest.raises(ValueError, match="window bounds"):
        AIMDController(min_window=0)
    with pytest.raises(ValueError, match="step or backoff"):
        AIMDController(backoff_factor=1.5)

    ctrl = AIMDController(
        initial=2, min_window=1, max_window=3, additive_step=1, backoff_factor=0.5
    )
    assert ctrl.window == 2
    assert ctrl.throttles == 0

    # Release when in_flight == 0 and when in_flight > 0
    ctrl.release_success()
    ctrl.release_throttle()
    ctrl.acquire()
    ctrl.release_throttle()
    assert ctrl.window == 1
    assert ctrl.throttles == 2

    # Acquire blocking until released by background thread
    assert ctrl.acquire() == 1
    unblocked = threading.Event()

    def waiter() -> None:
        ctrl.acquire()
        unblocked.set()
        ctrl.release_success()

    t = threading.Thread(target=waiter)
    t.start()
    time.sleep(0.08)
    ctrl.release_success()  # grows window 1 -> 2 and wakes waiter
    t.join(timeout=2.0)
    assert unblocked.is_set()

    # Grow up to max_window=3 and stay capped
    for _ in range(6):
        ctrl.acquire()
        ctrl.release_success()
    snap = ctrl.snapshot()
    assert snap["window"] == 3 and snap["in_flight"] == 0


def test_local_hash_cache_lifecycle(tmp_path: Path) -> None:
    # Error when db_path is an existing directory
    bad_dir = tmp_path / "is_a_dir"
    bad_dir.mkdir()
    with pytest.raises(GofileError, match="Cannot initialize hash cache"):
        LocalHashCache(bad_dir)

    db_file = tmp_path / "cache" / "hashes.sqlite3"
    cache = LocalHashCache(db_file)
    cache.store_many([])  # empty no-op

    src = tmp_path / "tree"
    src.mkdir()
    f1 = src / "a.txt"
    f2 = src / "b.txt"
    f1.write_bytes(b"alpha")
    f2.write_bytes(b"bravo")

    assert cache.lookup("missing.txt", f1.stat()) is None

    files = [{"path": "a.txt"}, {"path": "b.txt"}]
    res1, stats1 = cache.hash_tree(src, files, time.monotonic() + 30, lambda e: 30.0)
    assert stats1 == {"cache_hits": 0, "cache_misses": 2, "vanished": 0, "pruned": 0}
    assert res1["a.txt"]["md5"]

    # Second pass hits cache
    res2, stats2 = cache.hash_tree(src, files, time.monotonic() + 30, lambda e: 30.0)
    assert stats2 == {"cache_hits": 2, "cache_misses": 0, "vanished": 0, "pruned": 0}
    assert res2 == res1

    # Force checksum bypasses lookup
    _, stats_forced = cache.hash_tree(
        src, files, time.monotonic() + 30, lambda e: 30.0, force_checksum=True
    )
    assert stats_forced == {"cache_hits": 0, "cache_misses": 2, "vanished": 0, "pruned": 0}

    # Modify size/mtime -> lookup returns None
    f1.write_bytes(b"alpha-updated")
    assert cache.lookup("a.txt", f1.stat()) is None

    # Prune stale vs no-stale
    assert cache.prune_missing(["a.txt", "b.txt"]) == 0
    assert cache.prune_missing(["a.txt"]) == 1
    cache.close()


def test_ed25519_signing_and_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    kp = signing.generate_ed25519_keypair()
    other_kp = signing.generate_ed25519_keypair()
    doc = {"version": 2, "name": "bundle.iso"}
    signed = signing.sign_manifest(doc, kp["private_key"])
    v = signing.verify_manifest(signed, kp["public_key"])
    assert v["verified"] is True

    # Tampered payload
    tampered = dict(signed, name="evil.iso")
    with pytest.raises(GofileError, match="verification failed"):
        signing.verify_manifest(tampered, kp["public_key"])

    # Wrong trusted signer
    with pytest.raises(GofileError, match="does not match trusted signer"):
        signing.verify_manifest(signed, other_kp["public_key"])

    # Missing signature block
    with pytest.raises(GofileError, match="missing a valid gft_signature"):
        signing.verify_manifest({"a": 1}, kp["public_key"])

    # Malformed signature fields
    with pytest.raises(GofileError, match="Malformed signature fields"):
        signing.verify_manifest(
            {
                "gft_signature": {
                    "alg": signing.SIGN_ALG,
                    "signature": "abcd",
                    "public_key": kp["public_key"],
                }
            },
            kp["public_key"],
        )

    # Non-hex 128-char signature
    with pytest.raises(GofileError, match="Malformed Ed25519 signature hex"):
        signing.verify_manifest(
            {
                "gft_signature": {
                    "alg": signing.SIGN_ALG,
                    "signature": "z" * 128,
                    "public_key": kp["public_key"],
                }
            },
            kp["public_key"],
        )

    # Key decode errors
    with pytest.raises(GofileError, match="expected 64 hex"):
        signing.sign_manifest(doc, "1234")
    with pytest.raises(GofileError, match="malformed hexadecimal"):
        signing.sign_manifest(doc, "z" * 64)

    # Missing cryptography fallback
    monkeypatch.setattr(
        signing.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ImportError("no crypto")),
    )
    with pytest.raises(GofileError, match="gofile-tool\\[crypto\\]"):
        signing.generate_ed25519_keypair()


def test_keyring_store_all_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    assert keyring_store.parse_keyring_spec("gofile-tool:prod") == ("gofile-tool", "prod")
    with pytest.raises(GofileError, match="service:account"):
        keyring_store.parse_keyring_spec("nocolon")
    with pytest.raises(GofileError, match="non-empty"):
        keyring_store.parse_keyring_spec(" : ")

    mem: dict[tuple[str, str], str] = {}

    class FakeKeyring:
        def get_password(self, s: str, a: str) -> str | None:
            if s == "boom":
                raise RuntimeError("backend down")
            return mem.get((s, a))

        def set_password(self, s: str, a: str, val: str) -> None:
            if s == "boom":
                raise RuntimeError("write denied")
            mem[(s, a)] = val

        def delete_password(self, s: str, a: str) -> None:
            if s == "boom":
                raise RuntimeError("delete denied")
            mem.pop((s, a), None)

    monkeypatch.setattr(keyring_store.importlib, "import_module", lambda name: FakeKeyring())
    with pytest.raises(GofileError, match="not be empty"):
        keyring_store.set_keyring_secret("svc:acc", "   ")
    assert keyring_store.set_keyring_secret("svc:acc", " tok123 ")["ok"] is True
    assert keyring_store.get_keyring_secret("svc:acc") == "tok123"
    assert keyring_store.delete_keyring_secret("svc:acc")["ok"] is True

    with pytest.raises(GofileError, match="No credential stored"):
        keyring_store.get_keyring_secret("svc:acc")
    with pytest.raises(GofileError, match="lookup failed"):
        keyring_store.get_keyring_secret("boom:acc")
    with pytest.raises(GofileError, match="write failed"):
        keyring_store.set_keyring_secret("boom:acc", "secret")
    with pytest.raises(GofileError, match="delete failed"):
        keyring_store.delete_keyring_secret("boom:acc")

    monkeypatch.setattr(
        keyring_store.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ImportError("no keyring")),
    )
    with pytest.raises(GofileError, match="gofile-tool\\[keyring\\]"):
        keyring_store.get_keyring_secret("svc:acc")


def test_crypto_gftenc02_argon2id_x25519_siv_and_seekable_range(tmp_path: Path) -> None:
    # 1. Argon2id stream + random-access decrypt_range across multiple 1 MiB frames
    payload = os.urandom(crypto.FRAME_PLAIN_BYTES + 12345)
    enc_buf = io.BytesIO()
    stats = crypto.encrypt_stream(io.BytesIO(payload), enc_buf, "pw-argon", kdf="argon2id")
    assert stats["plain_bytes"] == len(payload)
    cipher_bytes = enc_buf.getvalue()

    dec_buf = io.BytesIO()
    dstats = crypto.decrypt_stream(io.BytesIO(cipher_bytes), dec_buf, "pw-argon")
    assert dec_buf.getvalue() == payload
    assert dstats["envelope"] == "GFTENC02"
    with pytest.raises(GofileError, match="Decryption failed"):
        crypto.decrypt_stream(io.BytesIO(cipher_bytes), io.BytesIO(), "wrong-pw")

    # V2 MODE_PBKDF2 header parse branch
    salt = b"s" * crypto.SALT_LEN
    nonce = b"n" * crypto.NONCE_LEN
    v2_pbkdf2_head = (
        crypto.MAGIC_V2 + bytes([crypto.MODE_PBKDF2]) + salt + nonce + bytes(crypto.X25519_KEY_LEN)
    )
    magic, _, _, hlen = crypto._parse_header_bytes(v2_pbkdf2_head, passphrase="pw")
    assert magic == crypto.MAGIC_V2 and hlen == crypto.HEADER_V2_LEN

    # Unsupported V2 mode byte
    bad_mode_head = crypto.MAGIC_V2 + bytes([99]) + salt + nonce + bytes(crypto.X25519_KEY_LEN)
    with pytest.raises(GofileError, match="Unsupported GFTENC02 mode byte"):
        crypto._parse_header_bytes(bad_mode_head, passphrase="pw")

    # Empty passphrase & bad KDF errors
    with pytest.raises(GofileError, match="must not be empty"):
        crypto.encrypt_stream(io.BytesIO(b"a"), io.BytesIO(), "", kdf="argon2id")
    with pytest.raises(GofileError, match="Unsupported KDF"):
        crypto.encrypt_stream(io.BytesIO(b"a"), io.BytesIO(), "pw", kdf="scrypt")

    # 2. X25519 public-key encryption & decryption
    kp = crypto.generate_x25519_keypair()
    x_enc = io.BytesIO()
    crypto.encrypt_stream(io.BytesIO(b"hello x25519"), x_enc, recipient_pubkey=kp["public_key"])
    x_dec = io.BytesIO()
    crypto.decrypt_stream(io.BytesIO(x_enc.getvalue()), x_dec, private_key=kp["private_key"])
    assert x_dec.getvalue() == b"hello x25519"

    with pytest.raises(GofileError, match="requires `private_key`"):
        crypto.decrypt_stream(io.BytesIO(x_enc.getvalue()), io.BytesIO())
    with pytest.raises(GofileError, match="expected 64 hex"):
        crypto._decode_x25519_hex("abcd", "key")
    with pytest.raises(GofileError, match="malformed hexadecimal"):
        crypto._decode_x25519_hex("z" * 64, "key")

    # 3. Random-access decrypt_range across frame boundary & edge cases
    def reader(off: int, ln: int) -> bytes:
        return cipher_bytes[off : off + ln]

    sl = crypto.decrypt_range(
        reader,
        len(cipher_bytes),
        crypto.FRAME_PLAIN_BYTES - 50,
        120,
        passphrase="pw-argon",
    )
    assert sl == payload[crypto.FRAME_PLAIN_BYTES - 50 : crypto.FRAME_PLAIN_BYTES + 70]
    # One header parse and key derivation serves every later read of the same stream.
    header = crypto.read_header(reader, len(cipher_bytes), passphrase="pw-argon")
    assert header[0] == crypto.MAGIC_V2 and header[3] == crypto.HEADER_V2_LEN
    assert crypto.decrypt_range(reader, len(cipher_bytes), 10, 25, header=header) == payload[10:35]
    assert crypto.decrypt_range(reader, len(cipher_bytes), 0, 10, header=header) == payload[:10]
    # Slice strictly inside first frame (last_frame < num_frames - 1)
    sl_first = crypto.decrypt_range(reader, len(cipher_bytes), 10, 25, passphrase="pw-argon")
    assert sl_first == payload[10:35]
    assert (
        crypto.decrypt_range(reader, len(cipher_bytes), len(payload) + 10, 5, passphrase="pw-argon")
        == b""
    )
    assert crypto.decrypt_range(reader, len(cipher_bytes), 0, 0, passphrase="pw-argon") == b""

    with pytest.raises(GofileError, match="non-negative"):
        crypto.decrypt_range(reader, len(cipher_bytes), -1, 5, passphrase="pw-argon")
    with pytest.raises(GofileError, match="smaller than minimum"):
        crypto.encrypted_geometry(crypto.HEADER_V2_LEN + 5, crypto.HEADER_V2_LEN)
    with pytest.raises(GofileError, match="Malformed final AEAD frame boundary"):
        crypto.encrypted_geometry(
            crypto.HEADER_V2_LEN + crypto.FULL_WIRE_FRAME + 3, crypto.HEADER_V2_LEN
        )
    with pytest.raises(GofileError, match="Short ciphertext read"):
        crypto.decrypt_range(
            lambda offset, length: cipher_bytes[offset : offset + min(length, 76)],
            len(cipher_bytes),
            0,
            10,
            passphrase="pw-argon",
        )

    # Corrupt frame length inside decrypt_range
    corrupt_len_bytes = (
        cipher_bytes[: crypto.HEADER_V2_LEN]
        + struct.pack(">I", crypto.FULL_WIRE_FRAME + 999)
        + cipher_bytes[crypto.HEADER_V2_LEN + 4 :]
    )
    with pytest.raises(GofileError, match="Corrupt frame length"):
        crypto.decrypt_range(
            lambda offset, length: corrupt_len_bytes[offset : offset + length],
            len(corrupt_len_bytes),
            0,
            10,
            passphrase="pw-argon",
        )
    # Wrong passphrase inside decrypt_range
    with pytest.raises(GofileError, match="Random-access decryption failed"):
        crypto.decrypt_range(reader, len(cipher_bytes), 0, 10, passphrase="wrong-password")

    # 4. AES-GCM-SIV deterministic filename encryption
    enc_name = crypto.encrypt_filename("secret-report.pdf", "name-key", context="dir1")
    assert crypto.decrypt_filename(enc_name, "name-key", context="dir1") == "secret-report.pdf"
    with pytest.raises(GofileError, match="Invalid single path component"):
        crypto.encrypt_filename("a/b", "name-key")
    with pytest.raises(GofileError, match="does not carry"):
        crypto.decrypt_filename("plain.txt", "name-key")
    with pytest.raises(GofileError, match="Malformed base64"):
        crypto.decrypt_filename(crypto.FILENAME_PREFIX + "a", "name-key")
    with pytest.raises(GofileError, match="Filename decryption failed"):
        crypto.decrypt_filename(enc_name, "wrong-key", context="dir1")
