"""Pack fallback: lost parity shards, healing of lost parts, manifest validation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import pack
from tests.support.repo_client import DirectUnpackClient, InMemoryGofileRepoClient


def _pack_children(client: Any, code: str, suffix: str) -> list[str]:
    return [
        key
        for key, entry in client.folders[code]["children"].items()
        if suffix in str(entry["name"])
    ]


def _parity_pack(
    tmp_path: Any, name: str, parity_shards: int
) -> tuple[InMemoryGofileRepoClient, Any, str]:
    """Upload a 4 MiB pack (four 1 MiB parts) and return `(client, source, pack folder)`."""
    client = InMemoryGofileRepoClient()
    src = tmp_path / name
    src.write_bytes(bytes(range(256)) * (16 << 10))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1 << 20, parity_shards=parity_shards
    )
    return client, src, str(up["pack_folder_id"])


def _share_state(target: Any, source: Any) -> Any:
    """Point a second in-memory client at the same remote state."""
    target.folders = source.folders
    target.http_blobs = source.http_blobs
    target.files_by_id = source.files_by_id
    target._seq = source._seq
    return target


class _CorruptingClient(InMemoryGofileRepoClient):
    """Fallback client whose staging directory gets one data part damaged."""

    victim_suffix = ".part.000002"

    def download(self, code: str, outdir: Any, **kw: Any) -> list[dict[str, Any]]:
        results = super().download(code, outdir, **kw)
        victim = next(Path(outdir).rglob(f"*{self.victim_suffix}"))
        victim.write_bytes(b"Z" * victim.stat().st_size)
        return results


class _FlakyClient(InMemoryGofileRepoClient):
    """Fallback client that reports one staged file as a failed download."""

    victim_suffix = ".part.000003"
    remove_victim = True

    def download(self, code: str, outdir: Any, **kw: Any) -> list[dict[str, Any]]:
        results = super().download(code, outdir, **kw)
        victim = next(Path(outdir).rglob(f"*{self.victim_suffix}"))
        if self.remove_victim:
            victim.unlink()
        for row in results:
            if row.get("file") == str(victim):
                row["ok"] = False
        return results


class _TruncatingClient(InMemoryGofileRepoClient):
    """Fallback client whose staging directory gets one data part cut short."""

    victim_suffix = ".part.000001"

    def download(self, code: str, outdir: Any, **kw: Any) -> list[dict[str, Any]]:
        results = super().download(code, outdir, **kw)
        victim = next(Path(outdir).rglob(f"*{self.victim_suffix}"))
        victim.write_bytes(victim.read_bytes()[:10])
        return results


class _BadParityClient(InMemoryGofileRepoClient):
    """Fallback client whose staging directory gets one parity shard damaged."""

    victim_suffix = ".parity.000001"

    def download(self, code: str, outdir: Any, **kw: Any) -> list[dict[str, Any]]:
        results = super().download(code, outdir, **kw)
        victim = next(Path(outdir).rglob(f"*{self.victim_suffix}"))
        victim.write_bytes(b"P" * victim.stat().st_size)
        return results


def test_pack_inspect_counts_lost_parity_shards(tmp_path: Any) -> None:
    """`healable` must follow the intact-shard count, not the manifest parity count."""
    client = InMemoryGofileRepoClient()
    src = tmp_path / "p.bin"
    src.write_bytes(b"abcd" * (1 << 20))  # 4 MiB -> four 1 MiB parts
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20, parity_shards=4)
    code = str(up["pack_folder_id"])
    children = client.folders[code]["children"]

    full = pack.pack_inspect(client, code)
    assert full["missing_parts"] == [] and full["missing_parity"] == []
    assert full["parity_present"] == 4 and full["intact_shards"] == full["part_count"] + 4
    assert full["healable"] is True

    # Lose every data part: four parity shards still rebuild the four parts.
    for key in _pack_children(client, code, ".part."):
        del children[key]
    only_parity = pack.pack_inspect(client, code)
    assert len(only_parity["missing_parts"]) == only_parity["part_count"]
    assert only_parity["healable"] is True

    # Lose one parity shard as well: three intact shards cannot rebuild four parts.
    del children[_pack_children(client, code, ".parity.")[0]]
    short = pack.pack_inspect(client, code)
    assert len(short["missing_parity"]) == 1
    assert short["parity_present"] == 3
    assert short["intact_shards"] == short["part_count"] - 1
    assert short["healable"] is False

    # The zero-temp-disk unpack agrees: three intact shards cannot rebuild four parts.
    direct = DirectUnpackClient()
    direct.folders = client.folders
    direct.http_blobs = client.http_blobs
    direct.files_by_id = client.files_by_id
    with pytest.raises(GofileError) as err:
        pack.pack_download(direct, code, tmp_path / "out", direct_unpack=True)
    assert err.value.code == "INTEGRITY_ERROR"
    assert "Insufficient intact shards" in str(err.value)


def test_pack_fallback_heals_missing_corrupt_and_failed_parts(tmp_path: Any) -> None:
    """The staging path (no `os.pwrite`) must rebuild lost parts from parity."""
    # A data part that no longer exists on the remote.
    client, src, code = _parity_pack(tmp_path, "a.bin", 4)
    del client.folders[code]["children"][_pack_children(client, code, ".part.000001")[0]]
    res = pack.pack_download(client, code, tmp_path / "out_missing", direct_unpack=True)
    assert res["ok"] is True and res["zero_temp_disk"] is False and res["recovered_shards"] == 1
    assert (tmp_path / "out_missing" / "a.bin").read_bytes() == src.read_bytes()

    # A staged part whose bytes no longer match the manifest.
    client2, src2, code2 = _parity_pack(tmp_path, "b.bin", 4)
    res_c = pack.pack_download(
        _share_state(_CorruptingClient(), client2), code2, tmp_path / "out_corrupt"
    )
    assert res_c["recovered_shards"] == 1
    assert (tmp_path / "out_corrupt" / "b.bin").read_bytes() == src2.read_bytes()

    # A part whose download failed is healed and reported as a warning.
    client3, src3, code3 = _parity_pack(tmp_path, "c.bin", 4)
    res_f = pack.pack_download(_share_state(_FlakyClient(), client3), code3, tmp_path / "out_flaky")
    assert res_f["recovered_shards"] == 1
    assert res_f["warnings"] == ["1 pack file(s) were unavailable and were healed from parity"]
    assert (tmp_path / "out_flaky" / "c.bin").read_bytes() == src3.read_bytes()

    # A parity shard that failed to download is not needed when every data part is intact.
    class _ParityFlaky(_FlakyClient):
        victim_suffix = ".parity.000000"
        remove_victim = False

    client4, src4, code4 = _parity_pack(tmp_path, "d.bin", 4)
    res_p = pack.pack_download(
        _share_state(_ParityFlaky(), client4), code4, tmp_path / "out_parity"
    )
    assert res_p["recovered_shards"] == 0 and "warnings" not in res_p
    assert (tmp_path / "out_parity" / "d.bin").read_bytes() == src4.read_bytes()


def test_pack_fallback_reports_unhealable_losses(tmp_path: Any) -> None:
    # More lost parts than parity shards.
    client, _src, code = _parity_pack(tmp_path, "e.bin", 2)
    children = client.folders[code]["children"]
    for key in _pack_children(client, code, ".part.")[:3]:
        del children[key]
    with pytest.raises(GofileError) as err:
        pack.pack_download(client, code, tmp_path / "out_e")
    assert err.value.code == "INTEGRITY_ERROR"
    assert "Missing or corrupt pack parts (3) exceed parity (2)" in str(err.value)
    assert not (tmp_path / "out_e" / "e.bin").exists()

    # The loss fits the parity count, but too few intact shards remain for Reed-Solomon.
    client2, _src2, code2 = _parity_pack(tmp_path, "f.bin", 4)
    children2 = client2.folders[code2]["children"]
    for key in _pack_children(client2, code2, ".part."):
        del children2[key]
    del children2[_pack_children(client2, code2, ".parity.")[0]]
    with pytest.raises(GofileError, match=r"Insufficient intact shards to reconstruct \(3 < 4\)"):
        pack.pack_download(client2, code2, tmp_path / "out_f")

    # Without parity the historical errors are preserved.
    client3, _src3, code3 = _parity_pack(tmp_path, "g.bin", 0)
    del client3.folders[code3]["children"][_pack_children(client3, code3, ".part.000000")[0]]
    with pytest.raises(GofileError, match="Missing pack part: g.bin.part.000000"):
        pack.pack_download(client3, code3, tmp_path / "out_g")
    client4, _src4, code4 = _parity_pack(tmp_path, "h.bin", 0)
    with pytest.raises(GofileError, match="Corrupt pack part: h.bin.part.000002"):
        pack.pack_download(_share_state(_CorruptingClient(), client4), code4, tmp_path / "out_h")

    # A failed download that parity cannot cover stays a partial failure.
    client5, _src5, code5 = _parity_pack(tmp_path, "i.bin", 0)
    with pytest.raises(GofileError) as err5:
        pack.pack_download(_share_state(_FlakyClient(), client5), code5, tmp_path / "out_i")
    assert err5.value.code == "PARTIAL_FAILURE"
    assert not (tmp_path / "out_i" / "i.bin").exists()

    # A forged parity shard that still matches its manifest digest reconstructs garbage.
    client6, _src6, code6 = _parity_pack(tmp_path, "j.bin", 4)
    children6 = client6.folders[code6]["children"]
    mkey = _pack_children(client6, code6, ".gftpack.json")[0]
    pkey = _pack_children(client6, code6, ".parity.000000")[0]
    doc = json.loads(client6.http_blobs[children6[mkey]["link"]])
    forged = b"F" * (1 << 20)
    client6.http_blobs[children6[pkey]["link"]] = forged
    for entry in doc["parity"]:
        if entry["name"] == children6[pkey]["name"]:
            entry["sha256"] = hashlib.sha256(forged).hexdigest()
    client6.http_blobs[children6[mkey]["link"]] = json.dumps(doc).encode("utf-8")
    del children6[_pack_children(client6, code6, ".part.000000")[0]]
    with pytest.raises(GofileError, match="Reed-Solomon healed shard failed SHA-256: 0"):
        pack.pack_download(client6, code6, tmp_path / "out_j")


def test_pack_manifest_validation_rejects_malformed_documents(tmp_path: Any) -> None:
    """Every structural defect in a `.gftpack.json` is a `SCHEMA_ERROR`, never a traceback."""
    client, _src, code = _parity_pack(tmp_path, "m.bin", 4)
    children = client.folders[code]["children"]
    mlink = str(children[_pack_children(client, code, ".gftpack.json")[0]]["link"])
    valid = json.loads(client.http_blobs[mlink])
    assert pack.pack_inspect(client, code)["ok"] is True

    def set_part(doc: dict[str, Any], **fields: Any) -> None:
        doc["parts"][0].update(fields)

    def set_parity(doc: dict[str, Any], **fields: Any) -> None:
        doc["parity"][0].update(fields)

    mutations: list[tuple[str, Any]] = [
        ("pack_version", lambda d: d.update(pack_version=3)),
        ("pack_version-bool", lambda d: d.update(pack_version=True)),
        ("parts-not-list", lambda d: d.update(parts="bad")),
        ("original-name-empty", lambda d: d.update(original_name="")),
        ("original-name-int", lambda d: d.update(original_name=5)),
        ("total-size-negative", lambda d: d.update(total_size=-1)),
        ("total-size-str", lambda d: d.update(total_size="10")),
        ("total-size-bool", lambda d: d.update(total_size=True)),
        ("part-count-mismatch", lambda d: d.update(part_count=99)),
        ("part-count-str", lambda d: d.update(part_count="4")),
        ("part-not-object", lambda d: d["parts"].__setitem__(0, "nope")),
        ("part-name-empty", lambda d: set_part(d, name="")),
        ("part-name-int", lambda d: set_part(d, name=5)),
        ("part-size-negative", lambda d: set_part(d, size=-1)),
        ("part-offset-str", lambda d: set_part(d, offset="x")),
        ("part-sha-int", lambda d: set_part(d, sha256=5)),
        ("part-sha-empty", lambda d: set_part(d, sha256="")),
        ("part-shard-code-int", lambda d: set_part(d, shard_code=5)),
        ("part-name-duplicate", lambda d: d["parts"][1].update(name=d["parts"][0]["name"])),
        ("part-offset-gap", lambda d: d["parts"][1].update(offset=d["parts"][1]["offset"] + 1)),
        ("parts-do-not-cover", lambda d: d.update(total_size=d["total_size"] + 1)),
        ("sha256-int", lambda d: d.update(sha256=5)),
        ("merkle-int", lambda d: d.update(merkle_sha256=5)),
        ("chunk-size-str", lambda d: d.update(chunk_size="1MiB")),
        ("parity-shards-str", lambda d: d.update(parity_shards="4")),
        ("parity-not-list", lambda d: d.update(parity="bad")),
        ("parity-declared-without-entries", lambda d: d.pop("parity")),
        ("shard-unit-missing", lambda d: d.pop("shard_unit")),
        ("shard-unit-zero", lambda d: d.update(shard_unit=0)),
        ("parity-count-mismatch", lambda d: d.update(parity_shards=5)),
        (
            "part-larger-than-shard-unit",
            lambda d: d.update(
                shard_unit=1, parity=[{**entry, "size": 1} for entry in d["parity"]]
            ),
        ),
        (
            "rs-limits",
            lambda d: d.update(
                parts=[
                    {"name": f"p{i}", "offset": 0, "size": 0, "sha256": "a" * 64}
                    for i in range(129)
                ],
                total_size=0,
                part_count=129,
                parity_shards=1,
                shard_unit=1,
                parity=[{"index": 0, "name": "par0", "size": 1, "sha256": "b" * 64}],
            ),
        ),
        ("parity-not-object", lambda d: d["parity"].__setitem__(0, "nope")),
        ("parity-index-range", lambda d: set_parity(d, index=9)),
        ("parity-index-str", lambda d: set_parity(d, index="0")),
        ("parity-index-duplicate", lambda d: d["parity"][1].update(index=0)),
        ("parity-name-duplicate", lambda d: set_parity(d, name=d["parts"][0]["name"])),
        ("parity-name-empty", lambda d: set_parity(d, name="")),
        ("parity-size-mismatch", lambda d: set_parity(d, size=5)),
        ("parity-sha-int", lambda d: set_parity(d, sha256=5)),
        ("parity-shard-code-int", lambda d: set_parity(d, shard_code=5)),
    ]
    for label, mutate in mutations:
        doc = json.loads(json.dumps(valid))
        mutate(doc)
        client.http_blobs[mlink] = json.dumps(doc).encode("utf-8")
        with pytest.raises(GofileError) as err:
            pack.pack_inspect(client, code)
        assert err.value.code == "SCHEMA_ERROR", label

    # A single-pass pack legitimately has no whole-file digest.
    nullable = json.loads(json.dumps(valid))
    nullable["sha256"] = None
    client.http_blobs[mlink] = json.dumps(nullable).encode("utf-8")
    assert pack.pack_inspect(client, code)["sha256"] is None

    for label, raw in (
        ("not-json", b"{not json"),
        ("bad-utf8", b"\xff\xfe\x00"),
        ("deep-nesting", b"[" * 200_000),
        ("json-array", b"[1, 2, 3]"),
        ("json-null", b"null"),
    ):
        client.http_blobs[mlink] = raw
        with pytest.raises(GofileError) as err:
            pack.pack_inspect(client, code)
        assert err.value.code == "SCHEMA_ERROR", label


def test_pack_fallback_handles_truncated_parts_short_tail_and_bad_parity(tmp_path: Any) -> None:
    # A truncated staged part counts as lost and is rebuilt from parity.
    client, src, code = _parity_pack(tmp_path, "k.bin", 4)
    res = pack.pack_download(_share_state(_TruncatingClient(), client), code, tmp_path / "out_k")
    assert res["recovered_shards"] == 1
    assert (tmp_path / "out_k" / "k.bin").read_bytes() == src.read_bytes()

    # Without parity a truncated part is still a plain integrity error.
    client2, _src2, code2 = _parity_pack(tmp_path, "l.bin", 0)
    with pytest.raises(GofileError, match="Corrupt pack part: l.bin.part.000001"):
        pack.pack_download(_share_state(_TruncatingClient(), client2), code2, tmp_path / "out_l")

    # A short final part is zero-padded to the shard unit before Reed-Solomon.
    client3 = InMemoryGofileRepoClient()
    src3 = tmp_path / "n.bin"
    src3.write_bytes(bytes(range(256)) * (16 << 10) + b"t" * 777)
    up3 = pack.pack_upload(client3, src3, folder_id="root1", chunk_size=1 << 20, parity_shards=4)
    code3 = str(up3["pack_folder_id"])
    del client3.folders[code3]["children"][_pack_children(client3, code3, ".part.000000")[0]]
    res3 = pack.pack_download(client3, code3, tmp_path / "out_n")
    assert res3["recovered_shards"] == 1 and res3["size"] == src3.stat().st_size
    assert (tmp_path / "out_n" / "n.bin").read_bytes() == src3.read_bytes()

    # A staged parity shard with the wrong bytes is skipped; the others still heal.
    client4, src4, code4 = _parity_pack(tmp_path, "o.bin", 4)
    del client4.folders[code4]["children"][_pack_children(client4, code4, ".part.000002")[0]]
    res4 = pack.pack_download(_share_state(_BadParityClient(), client4), code4, tmp_path / "out_o")
    assert res4["recovered_shards"] == 1
    assert (tmp_path / "out_o" / "o.bin").read_bytes() == src4.read_bytes()
