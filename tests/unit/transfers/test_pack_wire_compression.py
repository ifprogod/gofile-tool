"""Pack wire compression: adaptive codecs, roundtrips, decode defects, and upload retries."""

from __future__ import annotations

import hashlib
import io
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import requests

import gofile_tool.transfers.pack.transport as transport_mod
from gofile_tool import GofileError
from gofile_tool.transfers import pack
from gofile_tool.transfers.pack import compression as comp_mod
from gofile_tool.transfers.pack import heal as heal_mod
from gofile_tool.transfers.pack.compression import (
    PartDecoder,
    compress_bytes,
    compress_part,
    decode_bytes,
    prepare_spool,
    sample_codec,
)
from gofile_tool.transfers.pack.transport import (
    _upload_bytes_zero_disk,
    _upload_slice_zero_disk,
    _upload_spool_zero_disk,
)
from tests.support.pack_manifest import (
    pack_manifest_url,
    read_manifest,
    upload_pack,
    write_manifest,
)
from tests.support.repo_client import DirectUnpackClient, FakeResp, InMemoryGofileRepoClient

_ZEROS_PART = b"\x00" * (1 << 20)
_TEXT = b"level=info request completed status=200\n" * 60_000


def _ok_body(md5: str | None = None, size: int | None = None) -> bytes:
    data: dict[str, Any] = {"id": "up1"}
    if md5 is not None:
        data["md5"] = md5
    if size is not None:
        data["size"] = size
    return json.dumps({"status": "ok", "data": data}).encode("utf-8")


class _ScriptedSession:
    """Session whose POSTs consume a script of responses or exceptions."""

    def __init__(self, script: list[Any], owner: Any = None) -> None:
        # Share the caller's list so retries consume the script in order.
        self._script = script
        self._owner = owner
        if owner is not None:
            owner.posts = getattr(owner, "posts", 0)

    def __enter__(self) -> _ScriptedSession:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def post(self, url: str, data: Any = None, **kw: Any) -> Any:
        if self._owner is not None:
            self._owner.posts = getattr(self._owner, "posts", 0) + 1
        if hasattr(data, "read"):
            while data.read(65536):
                pass
        item = self._script.pop(0) if self._script else _ok_body()
        if isinstance(item, BaseException):
            raise item
        return item


class _DirectClient:
    """Minimal stream-capable client for exercising the zero-disk transports."""

    def __init__(self, script: list[Any] | None = None, retries: int = 0, pause: bool = True):
        self.token = "tok"
        self.deadline = 30.0
        self.retries = retries
        self.posts = 0
        self.limiter = SimpleNamespace(
            consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
        )
        self.paused: list[tuple[int, Any]] = []
        self._script = script if script is not None else [_ok_body()]
        if pause:
            # Instance attribute so `pause=False` leaves the name absent entirely.
            self.pause = self._record_pause  # type: ignore[method-assign]

    def remaining(self, end: float) -> float:
        return 5.0

    def session(self) -> _ScriptedSession:
        return _ScriptedSession(self._script, self)

    def _record_pause(self, attempt: int, end: float, retry_after: Any = None) -> None:
        self.paused.append((attempt, retry_after))


def test_sample_codec_picks_compressible_and_skips_random(tmp_path: Path) -> None:
    zeros = tmp_path / "zeros.bin"
    zeros.write_bytes(_ZEROS_PART * 3)
    assert sample_codec(zeros, 0, zeros.stat().st_size) in ("deflate", "zstd")

    random = tmp_path / "random.bin"
    random.write_bytes(__import__("os").urandom(2 << 20))
    assert sample_codec(random, 0, random.stat().st_size) is None

    assert sample_codec(zeros, 0, 0) is None
    # A sample starting past EOF is empty and stays raw.
    assert sample_codec(zeros, zeros.stat().st_size, 16) is None


def test_sample_codec_branches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    zeros = tmp_path / "zeros.bin"
    zeros.write_bytes(_ZEROS_PART)

    real_try = comp_mod._try_zstd
    # Without the zstd extra the deflate candidate still wins.
    monkeypatch.setattr(comp_mod, "_try_zstd", lambda: None)
    assert sample_codec(zeros, 0, len(_ZEROS_PART)) is not None

    # A hopeless deflate candidate hands the win to zstd.
    monkeypatch.setattr(comp_mod, "_try_zstd", real_try)
    real_zlib_compress = comp_mod.zlib.compress

    def flat_deflate(data: bytes, level: int = 6) -> bytes:
        return bytes(len(data))

    monkeypatch.setattr(comp_mod.zlib, "compress", flat_deflate)
    assert sample_codec(zeros, 0, len(_ZEROS_PART)) == "zstd"

    # A hopeless zstd candidate keeps deflate.
    monkeypatch.setattr(comp_mod.zlib, "compress", real_zlib_compress)

    class _FlatZstd:
        class ZstdCompressor:  # noqa: N801 - mirrors the real API
            def __init__(self, level: int = 3) -> None:
                pass

            def compress(self, data: bytes) -> bytes:
                return bytes(len(data))

    monkeypatch.setattr(comp_mod, "_try_zstd", lambda: _FlatZstd)
    assert sample_codec(zeros, 0, len(_ZEROS_PART)) == "deflate"


def test_compress_part_prepare_spool_and_truncation(tmp_path: Path) -> None:
    src = tmp_path / "src.bin"
    src.write_bytes(_ZEROS_PART)
    spool = tmp_path / "spool.bin"
    plain_sha, wire_md5, wire_len = compress_part(src, 0, len(_ZEROS_PART), "deflate", spool)
    payload = spool.read_bytes()
    assert plain_sha == hashlib.sha256(_ZEROS_PART).hexdigest()
    assert wire_md5 == hashlib.md5(payload, usedforsecurity=False).hexdigest()
    assert wire_len == len(payload) < len(_ZEROS_PART)
    assert decode_bytes(payload, "deflate") == _ZEROS_PART

    # The sample promised a win, but the full part (mostly random) disappoints.
    mixed = tmp_path / "mixed.bin"
    mixed.write_bytes(_ZEROS_PART + __import__("os").urandom(22 << 20))
    assert prepare_spool(mixed, 0, mixed.stat().st_size, "deflate", spool) is None

    with pytest.raises(GofileError, match="truncated during pack upload"):
        compress_from_truncated = io.BytesIO(b"ab")
        from gofile_tool.transfers.pack.compression import compress_from

        compress_from(compress_from_truncated, 10, "deflate", spool)

    assert compress_bytes(b"", "deflate") == b""
    with pytest.raises(GofileError, match="Unknown pack compression codec"):
        compress_bytes(b"x", "bogus")


def test_part_decoder_roundtrips_and_defects() -> None:
    payload = _TEXT[:700_000]
    for codec in ("deflate", "zstd"):
        wire = compress_bytes(payload, codec)
        assert decode_bytes(wire, codec) == payload

    with pytest.raises(GofileError, match="Unknown pack compression codec"):
        PartDecoder("bogus")

    # A zstd pack without the extra fails with the install hint, both directions.
    real_try = comp_mod._try_zstd
    comp_mod._try_zstd = lambda: None
    try:
        with pytest.raises(GofileError, match="gofile-tool\\[zstd\\]"):
            PartDecoder("zstd")
        with pytest.raises(GofileError, match="gofile-tool\\[zstd\\]"):
            compress_bytes(b"x", "zstd")
    finally:
        comp_mod._try_zstd = real_try

    # Garbage in, integrity error out — never a raw codec exception.
    with pytest.raises(GofileError, match="Corrupt compressed pack part"):
        PartDecoder("deflate").feed(b"not a deflate stream")
    with pytest.raises(GofileError, match="Corrupt compressed pack part"):
        PartDecoder("zstd").feed(b"\x00\x01\x02\x03junk")

    wire = compress_bytes(payload, "deflate")
    truncated = PartDecoder("deflate")
    truncated.feed(wire[: len(wire) // 2])
    with pytest.raises(GofileError, match="Truncated compressed pack part"):
        truncated.finish()

    trailing = PartDecoder("deflate")
    trailing.feed(wire + b"JUNK")
    with pytest.raises(GofileError, match="Corrupt compressed pack part"):
        trailing.finish()


def _compressible_pack(client: Any, tmp_path: Path, **kw: Any) -> tuple[Path, str]:
    src = tmp_path / "logs.txt"
    src.write_bytes(_TEXT)
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20, **kw)
    return src, str(up["pack_folder_id"])


def test_pack_upload_auto_roundtrip_direct_and_staged(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src, code = _compressible_pack(client, tmp_path)
    manifest = read_manifest(client, pack_manifest_url(client, code))
    codecs = [p.get("codec") for p in manifest["parts"]]
    assert codecs and set(codecs) <= {"deflate", "zstd"}

    # Wire bytes on the store are smaller than the plaintext slice they carry.
    part = manifest["parts"][0]
    stored = next(
        v["link"] and client.http_blobs[v["link"]]
        for v in client.folders[code]["children"].values()
        if str(v["name"]) == part["name"]
    )
    assert len(stored) < int(part["size"])

    out_direct = tmp_path / "out-direct"
    dl = pack.pack_download(client, code, out_direct, workers=2, direct_unpack=True)
    assert dl["ok"] is True and dl["verified"] is True
    assert (out_direct / "logs.txt").read_bytes() == src.read_bytes()

    out_staged = tmp_path / "out-staged"
    dl2 = pack.pack_download(client, code, out_staged, workers=2, direct_unpack=False)
    assert dl2["ok"] is True
    assert (out_staged / "logs.txt").read_bytes() == src.read_bytes()


def test_pack_upload_incompressible_and_off_stay_raw(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "blob.bin"
    src.write_bytes(__import__("os").urandom(3 << 20))
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20)
    manifest = read_manifest(client, pack_manifest_url(client, str(up["pack_folder_id"])))
    assert all("codec" not in p for p in manifest["parts"])

    text = tmp_path / "notes.txt"
    text.write_bytes(_TEXT)
    up2 = pack.pack_upload(client, text, folder_id="root1", chunk_size=1 << 20, compression="off")
    manifest2 = read_manifest(client, pack_manifest_url(client, str(up2["pack_folder_id"])))
    assert all("codec" not in p for p in manifest2["parts"])

    with pytest.raises(GofileError, match="compression"):
        pack.pack_upload(client, text, folder_id="root1", compression="sometimes")


def test_pack_upload_ratio_promise_falls_back_to_raw(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "mixed.bin"
    src.write_bytes(_ZEROS_PART + __import__("os").urandom(22 << 20))
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=23 << 20)
    manifest = read_manifest(client, pack_manifest_url(client, str(up["pack_folder_id"])))
    assert manifest["part_count"] == 1
    assert "codec" not in manifest["parts"][0]


def test_upload_slice_zero_disk_codec_path(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "s.bin"
    src.write_bytes(_ZEROS_PART)
    end = time.monotonic() + 30
    res = _upload_slice_zero_disk(
        client, src, "s.bin.part.000000", 0, len(_ZEROS_PART), "root1", end, "deflate"
    )
    assert res["codec"] == "deflate"
    assert res["sha256"] == hashlib.sha256(_ZEROS_PART).hexdigest()


def test_upload_spool_zero_disk_verifies_wire_size_and_md5(tmp_path: Path) -> None:
    src = tmp_path / "s.bin"
    src.write_bytes(_ZEROS_PART)
    spool = tmp_path / "spool.bin"
    plain_sha, wire_md5, wire_len = compress_part(src, 0, len(_ZEROS_PART), "deflate", spool)
    end = time.monotonic() + 30

    good = _DirectClient([FakeResp(200, _ok_body(md5=wire_md5, size=wire_len), {})])
    res = _upload_spool_zero_disk(good, spool, "p.bin", wire_md5, wire_len, plain_sha, "root1", end)
    assert res["file_id"] == "up1" and res["sha256"] == plain_sha

    bad_md5 = _DirectClient([FakeResp(200, _ok_body(md5="0" * 32, size=wire_len), {})])
    with pytest.raises(GofileError, match="MD5 mismatch"):
        _upload_spool_zero_disk(
            bad_md5, spool, "p.bin", wire_md5, wire_len, plain_sha, "root1", end
        )

    bad_size = _DirectClient([FakeResp(200, _ok_body(md5=wire_md5, size=wire_len + 7), {})])
    with pytest.raises(GofileError, match="size mismatch"):
        _upload_spool_zero_disk(
            bad_size, spool, "p.bin", wire_md5, wire_len, plain_sha, "root1", end
        )


def test_post_upload_retries_transient_then_succeeds() -> None:
    end = time.monotonic() + 30
    rate = FakeResp(429, b'{"status":"error"}', {"Retry-After": "3"})
    client = _DirectClient([rate, rate, FakeResp(200, _ok_body(), {})], retries=2)
    j = _upload_bytes_zero_disk(client, b'{"a":1}', "m.json", "root1", end)
    assert j["file_id"] == "up1"
    assert client.posts == 3
    assert [attempt for attempt, _ in client.paused] == [0, 1]
    assert client.paused[0][1] == "3"

    # The retry budget is exhausted after `retries` replays.
    giving_up = _DirectClient([rate], retries=0)
    with pytest.raises(GofileError, match="gave up after 1 attempt"):
        _upload_bytes_zero_disk(giving_up, b"x", "m.json", "root1", end)

    # Non-retryable API errors surface immediately, without the give-up wrapper.
    rejected = _DirectClient([FakeResp(400, b'{"status":"error"}', {})], retries=3)
    with pytest.raises(GofileError) as excinfo:
        _upload_bytes_zero_disk(rejected, b"x", "m.json", "root1", end)
    assert "gave up" not in str(excinfo.value)
    assert rejected.posts == 1

    # A connect timeout replays (nothing was sent); other transport errors do not.
    timed_out = _DirectClient(
        [requests.ConnectTimeout("t"), FakeResp(200, _ok_body(), {})], retries=1
    )
    assert _upload_bytes_zero_disk(timed_out, b"x", "m.json", "root1", end)["file_id"] == "up1"
    assert timed_out.posts == 2

    reset = _DirectClient([requests.ConnectionError("r"), FakeResp(200, _ok_body(), {})], retries=1)
    with pytest.raises(GofileError, match="completion is unknown"):
        _upload_bytes_zero_disk(reset, b"x", "m.json", "root1", end)
    assert reset.posts == 1


def test_post_upload_retry_falls_back_without_pause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    end = time.monotonic() + 30
    sleeps: list[float] = []
    monkeypatch.setattr(transport_mod.time, "sleep", sleeps.append)
    rate = FakeResp(429, b'{"status":"error"}', {})
    client = _DirectClient([rate, FakeResp(200, _ok_body(), {})], retries=1, pause=False)
    assert _upload_bytes_zero_disk(client, b"x", "m.json", "root1", end)["file_id"] == "up1"
    assert sleeps and sleeps[0] > 0


def test_dispatch_forwards_compression(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import gofile_tool.cli.extended_commands.dispatch as dispatch_mod

    captured: dict[str, Any] = {}

    def fake_upload(client: Any, target: Any, **kw: Any) -> dict[str, Any]:
        captured.update(kw)
        return {"ok": True}

    monkeypatch.setattr(pack, "pack_upload", fake_upload)
    target = tmp_path / "doc.txt"
    target.write_text("hello", encoding="utf-8")
    base = {
        "target": str(target),
        "folder_id": None,
        "chunk_size": 1 << 20,
        "workers": 4,
        "public": False,
        "parity_shards": 0,
        "policy": None,
        "sign_key_env": None,
    }
    dispatch_mod._cmd_pack_upload(object(), SimpleNamespace(**base, compression="off"))
    assert captured["compression"] == "off"

    captured.clear()
    dispatch_mod._cmd_pack_upload(object(), SimpleNamespace(**base, compression="auto"))
    assert "compression" not in captured


def test_manifest_rejects_unknown_codec(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    src, code = _compressible_pack(client, tmp_path)
    url = pack_manifest_url(client, code)
    doc = read_manifest(client, url)
    doc["parts"][0]["codec"] = "lz4"
    write_manifest(client, url, doc)
    with pytest.raises(GofileError, match="SCHEMA_ERROR|malformed"):
        pack.pack_inspect(client, code)


def test_send_non_direct_md5_mismatch_detected(tmp_path: Path) -> None:
    class BadMd5Client(InMemoryGofileRepoClient):
        def upload(
            self, path: Any, folder_id: str | None = None, public: bool = False, **kw: Any
        ) -> dict[str, Any]:
            res = super().upload(path, folder_id=folder_id, public=public, **kw)
            res["md5"] = "deadbeef" * 4
            return res

    client = BadMd5Client()
    text = tmp_path / "notes.txt"
    text.write_bytes(_TEXT)
    with pytest.raises(GofileError, match="MD5 mismatch"):
        pack.pack_upload(client, text, folder_id="root1", chunk_size=1 << 20)


def test_try_zstd_import_error_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(comp_mod.importlib, "import_module", boom)
    assert comp_mod._try_zstd() is None


def test_part_decoder_finish_wraps_unexpected_defects() -> None:
    decoder = PartDecoder("deflate")

    class _Exploding:
        @property
        def eof(self) -> bool:
            raise ValueError("state unavailable")

    decoder._obj = _Exploding()
    with pytest.raises(GofileError, match="Corrupt compressed pack part"):
        decoder.finish()


def test_staged_part_matches_rejects_raw_size_mismatch(tmp_path: Path) -> None:
    from gofile_tool.transfers.pack.download import _staged_part_matches

    path = tmp_path / "p.bin"
    path.write_bytes(b"12345")
    part = {"size": 9, "sha256": hashlib.sha256(b"12345").hexdigest()}
    assert _staged_part_matches(path, part) is False
    part_ok = {"size": 5, "sha256": hashlib.sha256(b"12345").hexdigest()}
    assert _staged_part_matches(path, part_ok) is True


def test_heal_fetch_skips_decoded_shard_with_wrong_digest(tmp_path: Path) -> None:
    """A well-formed wire stream over the wrong plaintext counts as corrupt."""
    client = InMemoryGofileRepoClient()
    src, code = _compressible_pack(client, tmp_path, parity_shards=2)
    manifest = read_manifest(client, pack_manifest_url(client, code))
    part0, part1 = manifest["parts"][0], manifest["parts"][1]
    by_name = {str(v["name"]): v for v in client.folders[code]["children"].values()}
    # Part 0 disappears; part 1 decodes cleanly but carries the wrong plaintext,
    # so the reconstruction stripe must skip it as corrupt (parity still heals).
    key0 = next(
        k for k, v in client.folders[code]["children"].items() if str(v["name"]) == part0["name"]
    )
    del client.folders[code]["children"][key0]
    codec = str(part1["codec"])
    client.http_blobs[by_name[part1["name"]]["link"]] = compress_bytes(
        b"\x01" * int(part1["size"]), codec
    )

    data = pack.pack_heal(client, code, source="auto", yes=True)
    assert data["heal"]["healed"] == 1 and data["heal"]["failed"] == 0


def test_heal_local_raw_part_without_codec(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A raw (compression=off) pack still heals through the plaintext copy branch."""
    client = InMemoryGofileRepoClient()
    src = tmp_path / "raw.bin"
    src.write_bytes(__import__("os").urandom((2 << 20) + 11))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1 << 20, parity_shards=2, compression="off"
    )
    code = str(up["pack_folder_id"])
    manifest = read_manifest(client, pack_manifest_url(client, code))
    assert all("codec" not in p for p in manifest["parts"])
    victim = next(
        k
        for k, v in client.folders[code]["children"].items()
        if str(v["name"]).endswith(".part.000001")
    )
    del client.folders[code]["children"][victim]

    data = pack.pack_heal(client, code, source_file=src, source="local", yes=True)
    assert data["heal"]["healed"] == 1 and data["heal"]["failed"] == 0


def test_pack_upload_direct_stream_posts_the_spool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a stream-capable client the compressed part goes through the direct POST."""
    import gofile_tool.transfers.pack.upload as upload_mod

    spool_calls: list[tuple[str, str]] = []
    real_spool = upload_mod._upload_spool_zero_disk

    def spy(
        client: Any,
        spool: Path,
        part_name: str,
        wire_md5: str,
        wire_len: int,
        plain_sha_hex: str,
        folder_id: str,
        end: float,
    ) -> dict[str, Any]:
        spool_calls.append((part_name, plain_sha_hex))
        return real_spool(
            client, spool, part_name, wire_md5, wire_len, plain_sha_hex, folder_id, end
        )

    monkeypatch.setattr(upload_mod, "_upload_spool_zero_disk", spy)
    monkeypatch.setattr(upload_mod, "_can_stream_directly", lambda c: True)
    client = DirectUnpackClient()
    src = tmp_path / "logs.txt"
    src.write_bytes(_TEXT)
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20)
    assert up["ok"] is True
    assert spool_calls and all(sha for _, sha in spool_calls)


def test_heal_local_raw_truncated_and_digest_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The raw copy branch still reports truncation and a tampered local source."""
    client = InMemoryGofileRepoClient()
    src = tmp_path / "raw.bin"
    src.write_bytes(__import__("os").urandom((2 << 20) + 11))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1 << 20, parity_shards=2, compression="off"
    )
    code = str(up["pack_folder_id"])
    victim = next(
        k
        for k, v in client.folders[code]["children"].items()
        if str(v["name"]).endswith(".part.000001")
    )
    del client.folders[code]["children"][victim]

    real_open_source = heal_mod.open_source

    class _Truncated:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __enter__(self) -> _Truncated:
            self._inner.__enter__()
            return self

        def __exit__(self, *exc: object) -> Any:
            return self._inner.__exit__(*exc)

        def seek(self, *a: object) -> int:
            return 0

        def read(self, *a: object) -> bytes:
            return b""

    monkeypatch.setattr(heal_mod, "open_source", lambda p: _Truncated(real_open_source(p)))
    data = pack.pack_heal(client, code, source_file=src, yes=True)
    assert data["heal"]["failed"] == 1
    assert "truncated" in data["heal"]["failures"][0]["error"]

    # A same-size but different local original fails the part digest check.
    monkeypatch.setattr(heal_mod, "open_source", real_open_source)
    tampered = tmp_path / "tampered.bin"
    tampered.write_bytes(__import__("os").urandom(src.stat().st_size))
    data2 = pack.pack_heal(client, code, source_file=tampered, yes=True)
    assert data2["heal"]["failed"] == 1
    assert "SHA-256" in data2["heal"]["failures"][0]["error"]


def test_direct_unpack_decoder_may_buffer_partial_input(tmp_path: Path) -> None:
    """A one-byte wire chunk decodes to nothing; the loop just keeps going."""
    client = DirectUnpackClient()
    src, code = _compressible_pack(client, tmp_path)
    manifest = read_manifest(client, pack_manifest_url(client, code))
    part = manifest["parts"][0]
    part_link = next(
        str(v["link"])
        for v in client.folders[code]["children"].values()
        if str(v["name"]) == part["name"]
    )
    wire = client.http_blobs[part_link]
    assert len(wire) > 1

    real_hook = client.get_hook

    def split_first_byte(url: str, headers: dict[str, Any], kw: Any) -> Any:
        if url == part_link:
            return FakeResp(200, wire, {"Content-Length": str(len(wire))}, [wire[:1], wire[1:]])
        return real_hook(url, headers, kw) if real_hook is not None else None

    client.get_hook = split_first_byte  # type: ignore[method-assign]

    out = tmp_path / "out-split"
    dl = pack.pack_download(client, code, out, workers=1, direct_unpack=True)
    assert dl["ok"] is True
    assert (out / "logs.txt").read_bytes() == src.read_bytes()


def test_staged_heal_reconstructs_raw_pack(tmp_path: Path) -> None:
    """A raw (no codec) pack still heals through the staged plaintext stripe."""
    client = DirectUnpackClient()
    src = tmp_path / "raw.bin"
    src.write_bytes(__import__("os").urandom((2 << 20) + 11))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1 << 20, parity_shards=2, compression="off"
    )
    code = str(up["pack_folder_id"])
    manifest = read_manifest(client, pack_manifest_url(client, code))
    victim_name = manifest["parts"][1]["name"]
    victim = next(
        v for v in client.folders[code]["children"].values() if str(v["name"]) == victim_name
    )
    size = int(manifest["parts"][1]["size"])
    client.http_blobs[victim["link"]] = b"Z" * size

    out = tmp_path / "out-raw-heal"
    dl = pack.pack_download(client, code, out, workers=2, direct_unpack=False)
    assert dl["ok"] is True and dl["recovered_shards"] == 1
    assert (out / "raw.bin").read_bytes() == src.read_bytes()


def test_pack_upload_reports_compression_savings(tmp_path: Path) -> None:
    """`pack_upload` exposes per-run compression stats for auto, raw, and off."""
    client = DirectUnpackClient()

    compressible = tmp_path / "logs.txt"
    compressible.write_bytes(_ZEROS_PART * 2)
    up_auto = pack.pack_upload(
        client,
        compressible,
        folder_id="root1",
        chunk_size=1 << 20,
        compression="auto",
        resume=False,  # measure fresh wire bytes, not resumed parts
    )
    comp = up_auto["compression"]
    assert comp["enabled"] == "auto"
    assert comp["parts_compressed"] > 0
    assert comp["parts_total"] == up_auto["part_count"]
    assert comp["plain_bytes"] == up_auto["total_size"]
    assert comp["wire_bytes"] < comp["plain_bytes"]

    up_off = pack.pack_upload(
        client,
        compressible,
        folder_id="root1",
        chunk_size=1 << 20,
        compression="off",
        resume=False,  # a resumed pack would report the previous run's codec
    )
    assert up_off["compression"] == {
        "enabled": "off",
        "parts_compressed": 0,
        "parts_total": up_off["part_count"],
        "wire_bytes": up_off["total_size"],
        "plain_bytes": up_off["total_size"],
    }

    incompressible = tmp_path / "random.bin"
    incompressible.write_bytes(os.urandom(2 << 20))
    up_rand = pack.pack_upload(
        client,
        incompressible,
        folder_id="root1",
        chunk_size=1 << 20,
        compression="auto",
    )
    assert up_rand["compression"] == {
        "enabled": "auto",
        "parts_compressed": 0,
        "parts_total": up_rand["part_count"],
        "wire_bytes": up_rand["total_size"],
        "plain_bytes": up_rand["total_size"],
    }


def test_pack_inspect_surfaces_compression_summary(tmp_path: Path) -> None:
    """Issue #84: inspect reports per-part codecs, wire sizes, and a one-line summary."""
    from gofile_tool.cli.output import compression_mention

    client = DirectUnpackClient()
    src = tmp_path / "logs.txt"
    src.write_bytes(_ZEROS_PART * 2)
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20, compression="auto")
    code = str(up["pack_folder_id"])
    insp = pack.pack_inspect(client, code)

    summary = insp["compression"]
    assert summary["parts_compressed"] > 0
    assert set(summary["codec_counts"]) <= {"deflate", "zstd"}
    assert sum(summary["codec_counts"].values()) == summary["parts_compressed"]
    assert summary["total_size"] == up["total_size"]
    # New manifests persist `wire_size`, so real savings are known.
    assert summary["wire_bytes"] < summary["total_size"]

    parts = insp["parts"]
    assert len(parts) == up["part_count"]
    assert sum(1 for p in parts if "codec" in p) == summary["parts_compressed"]
    assert all("wire_size" in p for p in parts if "codec" in p)

    mention = compression_mention(insp)
    assert mention is not None
    assert mention.startswith("compression: ")
    assert "wire" in mention


def test_pack_inspect_without_codecs_keeps_exact_output(tmp_path: Path) -> None:
    """Manifests without codecs keep the exact pre-existing inspect output."""
    client = DirectUnpackClient()
    _src, code, _url = upload_pack(client, tmp_path)
    insp = pack.pack_inspect(client, code)
    assert "compression" not in insp
    assert "parts" not in insp


def test_pack_inspect_wire_bytes_stays_absent_for_legacy_manifests(tmp_path: Path) -> None:
    """A compressed manifest without recorded wire sizes never gains an estimated wire_bytes."""
    client = DirectUnpackClient()
    src = tmp_path / "logs.txt"
    src.write_bytes(_ZEROS_PART * 2)
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20, compression="auto")
    code = str(up["pack_folder_id"])
    url = pack_manifest_url(client, code)
    doc = read_manifest(client, url)
    for part in doc["parts"]:
        part.pop("wire_size", None)
    write_manifest(client, url, doc)

    insp = pack.pack_inspect(client, code)
    assert insp["compression"]["parts_compressed"] > 0
    assert "wire_bytes" not in insp["compression"]
    assert all("codec" in p for p in insp["parts"])
    assert all("wire_size" not in p for p in insp["parts"])


def test_pack_inspect_wire_bytes_counts_plain_parts(tmp_path: Path) -> None:
    """wire_bytes = recorded wire sizes for compressed parts + sizes for plain parts."""
    client = DirectUnpackClient()
    src = tmp_path / "logs.txt"
    src.write_bytes(_ZEROS_PART * 2)
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20, compression="auto")
    code = str(up["pack_folder_id"])
    url = pack_manifest_url(client, code)
    doc = read_manifest(client, url)
    idx = next(i for i, part in enumerate(doc["parts"]) if part.get("codec"))
    expected = sum(
        int(p["size"]) if i == idx else int(p.get("wire_size", p["size"]))
        for i, p in enumerate(doc["parts"])
    )
    doc["parts"][idx].pop("codec", None)
    doc["parts"][idx].pop("wire_size", None)
    write_manifest(client, url, doc)

    insp = pack.pack_inspect(client, code)
    assert insp["compression"]["wire_bytes"] == expected
    assert insp["compression"]["parts_compressed"] == len(doc["parts"]) - 1
    assert "codec" not in insp["parts"][idx]


def test_pack_inspect_rejects_malformed_wire_size(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    _src, code, url = upload_pack(client, tmp_path)
    doc = read_manifest(client, url)
    doc["parts"][0]["wire_size"] = -1
    write_manifest(client, url, doc)
    with pytest.raises(GofileError, match="malformed"):
        pack.pack_inspect(client, code)
