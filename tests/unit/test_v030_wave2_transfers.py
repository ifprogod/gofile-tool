"""Comprehensive statement + branch coverage tests for v0.3.0 Wave 2 transfer engines:
`repo`, `pack` (RS parity + Merkle + direct_unpack + pack_inspect), `archive` (zst, xz,
seekable .gftidx Range extract, X25519/Argon2id), `download_worker` (`.part.gftseg`),
`sync` (`hash_cache`), and `dedup` (concurrent BFS remote walk).
"""

from __future__ import annotations

import hashlib
import io
import itertools
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest
import requests

from gofile_tool.api import dedup
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers import archive, crypto, download_worker, pack, repo, signing, sync
from gofile_tool.transfers.download import DownloadMixin
from gofile_tool.transfers.limiter import BandwidthLimiter

_DOUBLE_ID_SEQ = itertools.count(1)


class _Rendezvous:
    """Release every waiter once `parties` threads have arrived (deterministic races)."""

    def __init__(self, parties: int = 2, timeout: float = 10.0) -> None:
        self._cv = threading.Condition()
        self._parties = parties
        self._timeout = timeout
        self._arrived = 0

    def wait(self, timeout: float | None = None) -> None:
        with self._cv:
            self._arrived += 1
            if self._arrived >= self._parties:
                self._cv.notify_all()
            else:
                self._cv.wait(self._timeout)


class FakeResp:
    """Minimal `requests.Response` stand-in used by the in-memory Gofile double."""

    def __init__(
        self,
        status_code: int,
        body: bytes,
        headers: dict[str, str],
        chunks: list[bytes] | None = None,
    ) -> None:
        self.status_code = status_code
        self._body = body
        self.content = body
        self.headers = headers
        self._chunks = chunks

    def __enter__(self) -> "FakeResp":
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def close(self) -> None:
        pass

    def json(self) -> Any:
        return json.loads(self._body.decode("utf-8"))

    def iter_content(self, chunk_size: int = 65536) -> Any:
        if self._chunks is not None:
            yield from self._chunks
            return
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]


class InMemoryGofileRepoClient:
    """Deterministic in-memory Gofile service double for FastCDC repo, pack, and archive tests."""

    def __init__(self) -> None:
        self.token = "tok-repo"
        self.deadline = 60.0
        self.retries = 0
        self.limiter = BandwidthLimiter(0)
        self.cancel_event = None
        self.folders: dict[str, dict[str, Any]] = {
            "root1": {"id": "root1", "name": "root", "type": "folder", "children": {}}
        }
        self._seq = 0
        self.http_blobs: dict[str, bytes] = {}
        self.http_status_override: dict[str, int] = {}
        self.files_by_id: dict[str, dict[str, Any]] = {}
        self.info_code: str | None = None
        self.get_hook: Any = None
        self.upload_error: Any = None
        self.upload_barrier: Any = None

    def require_owner(self) -> None:
        if not self.token:
            raise GofileError("AUTH_REQUIRED", "owner required")

    def new_account(self) -> None:
        self.token = "tok-fresh"

    def set_public(self, folder_id: str) -> None:
        return None

    def remaining(self, end: float) -> float:
        return max(0.1, end - time.monotonic())

    def pause(self, attempt: int, end: float, retry_after: str | None = None) -> None:
        return None

    def _next_id(self, prefix: str = "id") -> str:
        self._seq += 1
        return f"{prefix}{next(_DOUBLE_ID_SEQ)}"

    def manage(self, action: str, target: str | None = None, **kw: Any) -> dict[str, Any]:
        if action == "mkdir":
            assert target is not None
            fid = self._next_id("dir")
            nm = str(kw["value"])
            self.folders[fid] = {"id": fid, "name": nm, "type": "folder", "children": {}}
            self.folders[target]["children"][fid] = {
                "id": fid,
                "name": nm,
                "type": "folder",
            }
            return {"status": "ok", "data": {"id": fid, "code": fid}}
        if action == "account":
            return {"status": "ok", "data": {"rootFolder": "root1"}}
        raise GofileError("INVALID_INPUT", action)

    def delete(self, ids: Any) -> dict[str, Any]:
        id_set = set(ids if isinstance(ids, (list, tuple, set)) else [ids])
        for f in self.folders.values():
            for k in list(f["children"]):
                if k in id_set:
                    del f["children"][k]
        return {"ok": True}

    def info(self, code: str, page: int = 1, page_size: int = 1000, **kw: Any) -> dict[str, Any]:
        if code in self.files_by_id:
            entry = self.files_by_id[code]
            return {"data": {"id": code, "type": "file", **entry}}
        if code not in self.folders:
            return {"data": {"type": "file", "id": code}}
        folder = self.folders[code]
        items = list(folder["children"].items())
        lo = (page - 1) * page_size
        hi = lo + page_size
        page_dict = dict(items[lo:hi])
        data: dict[str, Any] = {
            "id": folder["id"],
            "name": folder["name"],
            "type": "folder",
            "children": page_dict,
        }
        if self.info_code:
            data["code"] = self.info_code
        return {
            "data": data,
            "metadata": {"hasNextPage": hi < len(items)},
        }

    def walk(self, code: str, *, password: str | None = None, **kw: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []

        def visit(fid: str, prefix: list[str]) -> None:
            for ch in self.folders[fid]["children"].values():
                if ch["type"] == "folder":
                    visit(ch["id"], [*prefix, ch["name"]])
                else:
                    cp = dict(ch)
                    cp["_parts"] = list(prefix)
                    cp["path"] = "/".join([*prefix, ch["name"]])
                    out.append(cp)

        visit(code, [])
        return out

    def upload(
        self,
        path: str | os.PathLike[str],
        folder_id: str | None = None,
        public: bool = False,
        **kw: Any,
    ) -> dict[str, Any]:
        p = Path(path)
        data = p.read_bytes()
        parent = folder_id or "root1"
        if parent not in self.folders:
            self.folders[parent] = {"id": parent, "name": parent, "type": "folder", "children": {}}
        cid = self._next_id("file")
        url = f"https://store1.gofile.io/download/{cid}/{p.name}"
        self.http_blobs[url] = data
        entry = {
            "id": cid,
            "name": p.name,
            "type": "file",
            "size": len(data),
            "md5": hashlib.md5(data, usedforsecurity=False).hexdigest(),
            "link": url,
            "canAccess": True,
        }
        self.files_by_id[cid] = entry
        if self.upload_barrier is not None:
            self.upload_barrier.wait(timeout=15)
        if self.upload_error is not None:
            raise self.upload_error
        self.folders[parent]["children"][cid] = entry
        return {
            "ok": True,
            "file_id": cid,
            "folder_id": parent,
            "code": parent,
            "download_page": f"https://gofile.io/d/{parent}",
        }

    def download(
        self, code: str, outdir: str | os.PathLike[str], **kw: Any
    ) -> list[dict[str, Any]]:
        dest = Path(outdir)
        dest.mkdir(parents=True, exist_ok=True)
        results: list[dict[str, Any]] = []
        for item in self.walk(code):
            p = dest / item["name"]
            blob = self.http_blobs[item["link"]]
            p.write_bytes(blob)
            results.append({"file": str(p), "ok": True, "size": len(blob), "md5_ok": True})
        return results

    def session(self) -> Any:
        outer = self

        class FakeSession:
            def __enter__(self) -> "FakeSession":
                return self

            def __exit__(self, *args: object) -> None:
                pass

            def get(self, url: str, headers: dict[str, str] | None = None, **kw: Any) -> FakeResp:
                if outer.get_hook is not None:
                    hooked = outer.get_hook(url, headers or {}, kw)
                    if hooked is not None:
                        return hooked
                if url in outer.http_status_override:
                    return FakeResp(outer.http_status_override[url], b"", {})
                blob = outer.http_blobs[url]
                rng = (headers or {}).get("Range")
                if rng and rng.startswith("bytes="):
                    lo_s, hi_s = rng[6:].split("-", 1)
                    lo, hi = int(lo_s), int(hi_s)
                    sl = blob[lo : hi + 1]
                    return FakeResp(
                        206,
                        sl,
                        {"Content-Range": f"bytes {lo}-{lo + len(sl) - 1}/{len(blob)}"},
                    )
                return FakeResp(200, blob, {"Content-Length": str(len(blob))})

            def post(self, url: str, data: Any = None, **kw: Any) -> FakeResp:
                if hasattr(data, "read"):
                    while data.read(65536):
                        pass
                body = json.dumps({"status": "ok", "data": {"id": "up1"}}).encode("utf-8")
                return FakeResp(200, body, {"Content-Type": "application/json"})

        return FakeSession()


class DirectUnpackClient(DownloadMixin, InMemoryGofileRepoClient):
    """Client double whose `download` is the real `DownloadMixin.download`.

    This keeps `pack._can_direct_unpack()` honest (it requires the mixin method
    identity) so the zero-temp-disk `pwrite` unpack path is exercised end to end.
    """


def test_fastcdc_cut_windows_are_deterministic() -> None:
    # A remainder between min and avg is emitted whole, without the avg..max scan.
    tail = b"\x00" * 1500
    assert list(
        repo.fastcdc_chunks(io.BytesIO(tail), min_size=1024, avg_size=2048, max_size=4096)
    ) == [tail]

    # A crafted window satisfies the small mask inside min..avg. Fixed bytes keep the
    # branch covered; the random payloads elsewhere in this file must not be relied on.
    needle = hashlib.sha256(b"gft-fastcdc-needle-21").digest() * 2
    data = b"\x00" * 1024 + needle + b"\x00" * 6000
    sizes = [
        len(c)
        for c in repo.fastcdc_chunks(io.BytesIO(data), min_size=1024, avg_size=2048, max_size=4096)
    ]
    assert sizes == [1054, 4096, 1938]


def test_fastcdc_and_repo_end_to_end(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="Invalid FastCDC bounds"):
        list(repo.fastcdc_chunks(io.BytesIO(b"x"), min_size=512, avg_size=1024, max_size=2048))
    assert list(repo.fastcdc_chunks(io.BytesIO(b""))) == []
    assert list(
        repo.fastcdc_chunks(io.BytesIO(b"tiny"), min_size=1024, avg_size=2048, max_size=4096)
    ) == [b"tiny"]

    # Multi-chunk stream hitting min..avg and avg..max Gear cut windows
    big_data = hashlib.sha512(b"seed").digest() * 2000  # ~128 KiB
    chunks = list(
        repo.fastcdc_chunks(io.BytesIO(big_data), min_size=1024, avg_size=4096, max_size=8192)
    )
    assert len(chunks) > 4 and b"".join(chunks) == big_data

    client = InMemoryGofileRepoClient()
    # Uninitialized check
    with pytest.raises(GofileError, match="not an initialized gft repository"):
        repo.repo_snapshots(client, "root1")

    # Plain repo init + idempotent re-init
    init1 = repo.repo_init(client, "root1", encrypted=False)
    assert init1["already_initialized"] is False
    init2 = repo.repo_init(client, "root1", encrypted=False)
    assert init2["already_initialized"] is True

    # Create source tree with executable + subdir + duplicate content
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    f_exec = src / "run.sh"
    f_exec.write_bytes(b"#!/bin/sh\necho hi\n" * 400)
    os.chmod(f_exec, 0o755)
    (src / "sub" / "copy.txt").write_bytes(f_exec.read_bytes())
    (src / "other.bin").write_bytes(os.urandom(20_000))

    # Reject passphrase on unencrypted repo & bad workers / source
    with pytest.raises(GofileError, match="unencrypted repository"):
        repo.repo_backup(client, src, "root1", passphrase="secret")
    with pytest.raises(GofileError, match="workers must be"):
        repo.repo_backup(client, src, "root1", workers=0)
    with pytest.raises(GofileError, match="existing directory"):
        repo.repo_backup(client, tmp_path / "nope", "root1")

    sign_kp = signing.generate_ed25519_keypair()
    b1 = repo.repo_backup(
        client,
        src,
        "root1",
        tag="v1",
        sign_private_key=sign_kp["private_key"],
        min_chunk=1024,
        avg_chunk=2048,
        max_chunk=4096,
    )
    assert b1["ok"] is True and b1["signed"] is True and b1["deduped_chunks"] >= 1

    # Second backup deduplicates 100% of unchanged chunks
    b2 = repo.repo_backup(
        client, src, "root1", tag="v2", min_chunk=1024, avg_chunk=2048, max_chunk=4096
    )
    assert b2["uploaded_chunks"] == 0 and b2["deduped_chunks"] >= 2

    snaps = repo.repo_snapshots(client, "root1")
    assert snaps["count"] == 2

    # Restore specific signed snapshot + collision check + latest restore
    out1 = tmp_path / "restored1"
    r1 = repo.repo_restore(
        client,
        "root1",
        b1["snapshot_id"],
        out1,
        verify_pubkey=sign_kp["public_key"],
    )
    assert r1["restored_files"] == 3
    assert (out1 / "sub" / "copy.txt").read_bytes() == f_exec.read_bytes()
    with pytest.raises(GofileError, match="already exists"):
        repo.repo_restore(client, "root1", "latest", out1)
    with pytest.raises(GofileError, match="Snapshot not found"):
        repo.repo_restore(client, "root1", "nonexistent", tmp_path / "r_none")
    with pytest.raises(GofileError, match="workers must be"):
        repo.repo_restore(client, "root1", "latest", tmp_path / "r_w", workers=0)

    # Inject an orphan chunk, run repo_check with prune=False then prune=True
    obj_fid = init1["objects_folder_id"]
    orphan_path = tmp_path / ("f" * 64 + ".blk")
    orphan_path.write_bytes(b"orphan")
    client.upload(orphan_path, folder_id=obj_fid)
    chk1 = repo.repo_check(client, "root1", prune=False)
    assert chk1["orphan_chunks"] == 1 and chk1["pruned_chunks"] == 0
    chk2 = repo.repo_check(client, "root1", prune=True)
    assert chk2["pruned_chunks"] == 1

    # Encrypted repo round-trip
    client.folders["enc-root"] = {"id": "enc-root", "name": "enc", "type": "folder", "children": {}}
    repo.repo_init(client, "enc-root", encrypted=True)
    with pytest.raises(GofileError, match="requires passphrase"):
        repo.repo_backup(client, src, "enc-root")
    eb = repo.repo_backup(
        client,
        src,
        "enc-root",
        passphrase="repo-secret",
        min_chunk=1024,
        avg_chunk=2048,
        max_chunk=4096,
    )
    with pytest.raises(GofileError, match="requires passphrase"):
        repo.repo_restore(client, "enc-root", "latest", tmp_path / "er0")
    er = repo.repo_restore(
        client, "enc-root", eb["snapshot_id"], tmp_path / "er1", passphrase="repo-secret"
    )
    assert er["restored_files"] == 3


def test_pack_reed_solomon_direct_unpack_signing_and_inspect(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    client.folders["pack-parent"] = {
        "id": "pack-parent",
        "name": "pack-parent",
        "type": "folder",
        "children": {},
    }
    src_file = tmp_path / "dataset.bin"
    payload = os.urandom(2 * 1024 * 1024 + 3333)
    src_file.write_bytes(payload)
    sign_kp = signing.generate_ed25519_keypair()

    up = pack.pack_upload(
        client,
        src_file,
        folder_id="pack-parent",
        chunk_size=1024 * 1024,
        workers=3,
        parity_shards=2,
        sign_private_key=sign_kp["private_key"],
    )
    assert up["parity_shards"] == 2 and up["signed"] is True and up["merkle_sha256"]
    pack_code = up["pack_folder_id"]

    # Inspect remote manifest + signature without downloading parts
    inspected = pack.pack_inspect(client, pack_code, verify_pubkey=sign_kp["public_key"])
    assert inspected["parity_shards"] == 2 and inspected["signature_verified"] is True

    # Delete ONE data part from remote folder -> direct_unpack heals via Reed-Solomon!
    pchildren = client.folders[pack_code]["children"]
    part0_id = next(k for k, v in pchildren.items() if v["name"].endswith(".part.000000"))
    del pchildren[part0_id]

    out_dir = tmp_path / "unpacked"
    dl = pack.pack_download(
        client,
        pack_code,
        out_dir,
        workers=2,
        direct_unpack=True,
        verify_pubkey=sign_kp["public_key"],
    )
    assert dl["ok"] is True and dl["recovered_shards"] == 1
    assert (out_dir / "dataset.bin").read_bytes() == payload


def test_archive_zstd_xz_seekable_index_and_x25519(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "proj"
    (src / "pkg").mkdir(parents=True)
    (src / "pkg" / "mod.py").write_bytes(b"VALUE = 42\n" * 100)
    (src / "README.txt").write_bytes(b"hello seekable tar\n")

    # 1. Zstandard (.tar.zst) upload + download round-trip
    z_up = archive.archive_upload(client, src, folder_id="root1", compression="zstd")
    assert z_up["compression"] == "zst"
    z_out = tmp_path / "z_out"
    z_dl = archive.archive_download(client, "root1", z_out)
    assert z_dl["extracted_count"] == 2
    assert (z_out / "pkg" / "mod.py").read_bytes() == (src / "pkg" / "mod.py").read_bytes()

    # 2. XZ (.tar.xz) + X25519 recipient encryption round-trip
    client.folders["xz-dir"] = {"id": "xz-dir", "name": "xz", "type": "folder", "children": {}}
    x_kp = crypto.generate_x25519_keypair()
    xz_up = archive.archive_upload(
        client,
        src,
        folder_id="xz-dir",
        compression="xz",
        recipient_pubkey=x_kp["public_key"],
    )
    assert xz_up["encrypted"] is True
    xz_out = tmp_path / "xz_out"
    with pytest.raises(GofileError, match="GFTENC-encrypted"):
        archive.archive_download(client, "xz-dir", xz_out)
    xz_dl = archive.archive_download(client, "xz-dir", xz_out, private_key=x_kp["private_key"])
    assert xz_dl["decrypted"] is True and xz_dl["extracted_count"] == 2

    # 3. Uncompressed .tar + .gftidx.json single-member HTTP Range extraction
    client.folders["idx-dir"] = {"id": "idx-dir", "name": "idx", "type": "folder", "children": {}}
    with pytest.raises(GofileError, match="requires `compression='none'`"):
        archive.archive_upload(client, src, folder_id="idx-dir", compression="gz", with_index=True)
    idx_up = archive.archive_upload(
        client, src, folder_id="idx-dir", compression="none", with_index=True
    )
    assert idx_up["indexed_members"] == 2
    single_out = tmp_path / "single_out"
    ext_res = archive.archive_extract_member(client, "idx-dir", "pkg/mod.py", single_out)
    assert ext_res["ok"] is True
    assert (single_out / "pkg" / "mod.py").read_bytes() == (src / "pkg" / "mod.py").read_bytes()
    with pytest.raises(GofileError, match="already exists"):
        archive.archive_extract_member(client, "idx-dir", "pkg/mod.py", single_out)
    with pytest.raises(GofileError, match="not found in archive index"):
        archive.archive_extract_member(client, "idx-dir", "missing.txt", single_out)

    # Missing zstandard error branch
    monkeypatch.setattr(
        archive.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ImportError("no zstd")),
    )
    with pytest.raises(GofileError, match="gofile-tool\\[zstd\\]"):
        archive._zstd_module()


def test_download_worker_resumable_segment_bitmap(tmp_path: Path) -> None:
    payload = os.urandom(2 * 1024 * 1024 + 500)
    md5_hex = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    url = "https://store2.gofile.io/download/f1/big.bin"

    calls = {"seg1_fail_once": True, "seg0_requests": 0}

    class SegClient:
        deadline = 60.0
        token = "tok"
        retries = 0
        limiter = BandwidthLimiter(0)
        cancel_event = None

        def remaining(self, end: float) -> float:
            return 30.0

        def pause(self, attempt: int, end: float, retry_after: str | None = None) -> None:
            return None

        def session(self) -> Any:
            class R:
                def __init__(self, code: int, body: bytes, hdrs: dict[str, str]) -> None:
                    self.status_code = code
                    self._body = body
                    self.headers = hdrs

                def __enter__(self) -> "R":
                    return self

                def __exit__(self, *args: object) -> None:
                    pass

                def close(self) -> None:
                    pass

                def iter_content(self, chunk_size: int = 65536) -> Any:
                    yield self._body

            class S:
                def __enter__(self) -> "S":
                    return self

                def __exit__(self, *args: object) -> None:
                    pass

                def get(self, u: str, headers: dict[str, str], **kw: Any) -> R:
                    lo_s, hi_s = headers["Range"][6:].split("-", 1)
                    lo, hi = int(lo_s), int(hi_s)
                    if lo == 0:
                        calls["seg0_requests"] += 1
                    elif calls["seg1_fail_once"]:
                        calls["seg1_fail_once"] = False
                        return R(503, b"", {})
                    sl = payload[lo : hi + 1]
                    return R(206, sl, {"Content-Range": f"bytes {lo}-{hi}/{len(payload)}"})

            return S()

    fmeta = {
        "id": "f1",
        "name": "big.bin",
        "size": len(payload),
        "md5": md5_hex,
        "link": url,
        "canAccess": True,
    }
    client = SegClient()
    # First attempt fails on segment 1 AFTER persisting segment 0 in `.part.gftseg`!
    res1 = download_worker.transfer_one(
        client, fmeta, tmp_path, verify=True, segments=2, resume_segments=True
    )
    assert res1["ok"] is False
    assert calls["seg0_requests"] == 1

    # Second attempt verifies segment 0 from `.part.gftseg` without re-requesting bytes 0..!
    res2 = download_worker.transfer_one(
        client, fmeta, tmp_path, verify=True, segments=2, resume_segments=True
    )
    assert res2["ok"] is True
    assert calls["seg0_requests"] == 1
    assert (tmp_path / "big.bin").read_bytes() == payload


def test_sync_with_sqlite_hash_cache_and_concurrent_dedup(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "sync_src"
    src.mkdir()
    (src / "a.txt").write_bytes(b"hello sync cache")
    db_path = tmp_path / "hashes.sqlite3"

    r1 = sync.sync_push(client, src, "root1", hash_cache=db_path)
    assert r1["uploaded"] == 1
    # Second sync_push hits SQLite hash_cache (0 disk re-hash misses!)
    r2 = sync.sync_push(client, src, "root1", hash_cache=db_path)
    assert r2["skipped"] == 1

    r3 = sync.sync_bidirectional(client, src, "root1", hash_cache=db_path)
    assert r3["uploaded"] == 0 and r3["downloaded"] == 0
    assert r3["pull"]["skipped"] == 1 and r3["push"]["skipped"] == 1

    # Concurrent BFS dedup across nested subfolders
    sub = client.manage("mkdir", "root1", value="nested")["data"]["id"]
    dup = tmp_path / "dup.txt"
    dup.write_bytes(b"hello sync cache")
    client.upload(dup, folder_id=sub)
    dd = dedup.dedup_folder(client, "root1", recursive=True, apply=True)
    assert dd["duplicate_files"] == 1 and dd["deleted_files"] == 1


# --------------------------------------------------------------------------------------
# Shared helpers for the v0.3.0 Wave 2 edge-case suite
# --------------------------------------------------------------------------------------


def _pack_manifest_url(client: Any, code: str) -> str:
    for entry in client.folders[code]["children"].values():
        if entry["name"].endswith(".gftpack.json"):
            return str(entry["link"])
    raise AssertionError("manifest not found")


def _pack_part_urls(client: Any, code: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for entry in client.folders[code]["children"].values():
        name = str(entry["name"])
        if ".part." in name or ".parity." in name:
            out[name] = str(entry["link"])
    return out


def _upload_pack(
    client: Any,
    tmp_path: Path,
    *,
    name: str = "data.bin",
    size: int = 2 * 1024 * 1024 + 3333,
    parity_shards: int = 2,
    sign_private_key: str | None = None,
    chunk_size: int = 1024 * 1024,
) -> tuple[Path, str, str]:
    src = tmp_path / name
    src.write_bytes(os.urandom(size))
    up = pack.pack_upload(
        client,
        src,
        folder_id="root1",
        chunk_size=chunk_size,
        parity_shards=parity_shards,
        sign_private_key=sign_private_key,
    )
    code = str(up["pack_folder_id"])
    return src, code, _pack_manifest_url(client, code)


def _read_manifest(client: Any, url: str) -> dict[str, Any]:
    return json.loads(client.http_blobs[url].decode("utf-8"))


def _write_manifest(client: Any, url: str, doc: dict[str, Any]) -> None:
    client.http_blobs[url] = json.dumps(doc, indent=2).encode("utf-8")


def _drop_remote(client: Any, code: str, suffix: str) -> str:
    """Remove one remote child whose name ends with `suffix` and return its URL."""
    for key, entry in list(client.folders[code]["children"].items()):
        if str(entry["name"]).endswith(suffix):
            del client.folders[code]["children"][key]
            return str(entry["link"])
    raise AssertionError(f"no remote child ending with {suffix}")


# --------------------------------------------------------------------------------------
# pack.py
# --------------------------------------------------------------------------------------


def test_pack_upload_validation_single_pass_and_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "payload.bin"
    src.write_bytes(os.urandom(1024 * 1024 + 5))

    with pytest.raises(GofileError, match="chunk_size"):
        pack.pack_upload(client, src, chunk_size=1024)
    with pytest.raises(GofileError, match="workers"):
        pack.pack_upload(client, src, workers=0)
    with pytest.raises(GofileError, match="parity_shards"):
        pack.pack_upload(client, src, parity_shards=99)
    with pytest.raises(GofileError, match="regular file"):
        pack.pack_upload(client, tmp_path / "missing.bin")

    # R-09: a parity pack above the data-shard ceiling raises chunk_size instead of failing.
    monkeypatch.setattr(pack, "MAX_DATA_SHARDS", 1)
    limited = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1024 * 1024, parity_shards=1
    )
    assert limited["part_count"] == 1
    assert limited["chunk_size"] == 2 * 1024 * 1024
    assert limited["warnings"] and "at most 1 data shards" in limited["warnings"][0]
    monkeypatch.undo()

    progress: list[tuple[int, int]] = []
    up = pack.pack_upload(
        client,
        src,
        folder_id="root1",
        chunk_size=1024 * 1024,
        single_pass=True,
        progress_callback=lambda done, total: progress.append((done, total)),
    )
    assert up["pack_version"] == 2
    assert up["sha256"] == up["merkle_sha256"]
    assert progress and progress[-1] == (src.stat().st_size, src.stat().st_size)

    # `folder_id=None` resolves the account root folder instead.
    up2 = pack.pack_upload(client, src, chunk_size=1024 * 1024)
    assert up2["ok"] is True and up2["pack_folder_id"]


def test_pack_zero_disk_buffer_upload_and_shard_striping(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    end = time.monotonic() + 30
    res = pack._upload_raw_buffer(client, b"hello-bytes", "x.bin", "root1", end, direct=True)
    assert res["file_id"] == "up1" and res["sha256"] == hashlib.sha256(b"hello-bytes").hexdigest()

    aux = InMemoryGofileRepoClient()
    aux.folders = client.folders
    aux.http_blobs = client.http_blobs
    aux.files_by_id = client.files_by_id
    aux.token = ""
    src = tmp_path / "shard.bin"
    src.write_bytes(os.urandom(2 * 1024 * 1024 + 11))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1024 * 1024, parity_shards=2, shard_clients=[aux]
    )
    assert up["pack_version"] == 2
    assert aux.token == "tok-fresh"
    code = str(up["pack_folder_id"])
    doc = _read_manifest(client, _pack_manifest_url(client, code))
    shard_codes = {p.get("shard_code") for p in doc["parts"]}
    assert shard_codes and all(sc for sc in shard_codes)
    assert all(p.get("shard_code") for p in doc.get("parity", []))

    # Inspect resolves the shard folder and reports the shard part as present.
    insp = pack.pack_inspect(client, code)
    assert insp["missing_parts"] == []
    shard_code = next(sc for sc in shard_codes if sc)
    for key, entry in list(client.folders[shard_code]["children"].items()):
        if ".part." in str(entry["name"]):
            del client.folders[shard_code]["children"][key]
            break
    insp2 = pack.pack_inspect(client, code)
    assert len(insp2["missing_parts"]) == 1
    assert insp2["healable"] is True

    # The zero-temp-disk unpack resolves shard parts through their shard folder.
    direct = DirectUnpackClient()
    direct.folders = client.folders
    direct.http_blobs = client.http_blobs
    direct.files_by_id = client.files_by_id
    restored = pack.pack_download(direct, code, tmp_path / "shard_out", direct_unpack=True)
    assert restored["ok"] is True
    assert (tmp_path / "shard_out" / "shard.bin").read_bytes() == src.read_bytes()


def test_pack_shard_target_falls_back_to_folder_id(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    aux = InMemoryGofileRepoClient()
    aux.folders = client.folders
    aux.http_blobs = client.http_blobs
    aux.files_by_id = client.files_by_id
    aux.info_code = ""
    src = tmp_path / "shard2.bin"
    src.write_bytes(os.urandom(1024 * 1024 + 3))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1024 * 1024, shard_clients=[aux]
    )
    code = str(up["pack_folder_id"])
    doc = _read_manifest(client, _pack_manifest_url(client, code))
    shard_codes = [p.get("shard_code") for p in doc["parts"] if p.get("shard_code")]
    assert shard_codes and all(sc in client.folders for sc in shard_codes)


def test_pack_inspect_error_branches(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    client.folders["empty"] = {"id": "empty", "name": "empty", "type": "folder", "children": {}}
    with pytest.raises(GofileError, match="exactly one"):
        pack.pack_inspect(client, "empty")

    client.token = ""
    src, code, manifest_url = _upload_pack(client, tmp_path, parity_shards=0)
    assert client.token == "tok-fresh"

    client.http_status_override[manifest_url] = 500
    with pytest.raises(GofileError, match="Remote fetch failed"):
        pack.pack_inspect(client, code)
    del client.http_status_override[manifest_url]

    # An empty chunk in the manifest stream is skipped.
    body = client.http_blobs[manifest_url]
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, body, {}, chunks=[b"", body]) if url == manifest_url else None
    )
    assert pack.pack_inspect(client, code)["ok"] is True
    client.get_hook = None

    # A remote entry without a usable name is ignored while indexing the pack.
    class OddWalkClient(InMemoryGofileRepoClient):
        def walk(
            self, code: str, *, password: str | None = None, **kw: Any
        ) -> list[dict[str, Any]]:
            items = list(super().walk(code, password=password, **kw))
            items.append({"name": None, "link": "https://store1.gofile.io/download/x/y"})
            return items

    odd = OddWalkClient()
    odd.folders = client.folders
    odd.http_blobs = client.http_blobs
    odd.files_by_id = client.files_by_id
    assert pack.pack_inspect(odd, code)["ok"] is True

    client.token = ""
    assert pack.pack_inspect(client, code)["ok"] is True
    assert client.token == "tok-fresh"

    insp = pack.pack_inspect(client, code)
    assert insp["signature_verified"] is False
    assert insp["pack_version"] == 1 and insp["healable"] is True

    _drop_remote(client, code, ".part.000000")
    insp2 = pack.pack_inspect(client, code)
    assert len(insp2["missing_parts"]) == 1


def test_pack_direct_unpack_guard_clauses(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    client.folders["empty"] = {"id": "empty", "name": "empty", "type": "folder", "children": {}}
    with pytest.raises(GofileError, match="exactly one"):
        pack.pack_download(client, "empty", tmp_path / "o1", direct_unpack=True)

    src, code, _manifest_url = _upload_pack(client, tmp_path, parity_shards=0)
    out = tmp_path / "guard"
    out.mkdir()
    (out / "data.bin").write_bytes(b"occupied")
    with pytest.raises(GofileError, match="already exists"):
        pack.pack_download(client, code, out, direct_unpack=True)

    client.token = ""
    ok = pack.pack_download(client, code, tmp_path / "guard2", direct_unpack=True)
    assert ok["ok"] is True and client.token == "tok-fresh"


def test_pack_direct_unpack_heals_with_parity_and_progress(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src, code, manifest_url = _upload_pack(client, tmp_path, parity_shards=2)
    parts = _pack_part_urls(client, code)
    data_url = next(url for name, url in parts.items() if ".part.000000" in name)
    parity_url = next(url for name, url in parts.items() if ".parity." in name)

    # A missing data shard is healed through the Reed-Solomon parity block.
    _drop_remote(client, code, ".part.000000")
    out = tmp_path / "healed"
    progress: list[tuple[int, int]] = []
    res = pack.pack_download(
        client,
        code,
        out,
        workers=2,
        direct_unpack=True,
        progress_callback=lambda done, total: progress.append((done, total)),
    )
    assert res["recovered_shards"] == 1 and res["zero_temp_disk"] is True
    assert (out / "data.bin").read_bytes() == src.read_bytes()
    assert progress

    # A missing parity block is tolerated while another parity block still heals the data.
    client2 = DirectUnpackClient()
    src2, code2, _m2 = _upload_pack(client2, tmp_path, name="h2.bin", parity_shards=2)
    _drop_remote(client2, code2, ".part.000000")
    _drop_remote(client2, code2, ".parity.000001")
    res2 = pack.pack_download(client2, code2, tmp_path / "healed2", workers=2, direct_unpack=True)
    assert res2["recovered_shards"] == 1
    assert (tmp_path / "healed2" / "h2.bin").read_bytes() == src2.read_bytes()
    assert data_url and parity_url


def test_pack_direct_unpack_part_failure_modes(tmp_path: Path) -> None:
    # 1) HTTP 500 on a part with no parity -> a transport error, never "corrupt pack".
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f1.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)
    client.http_status_override[part_url] = 500
    with pytest.raises(GofileError) as exc1:
        pack.pack_download(client, code, tmp_path / "p1", direct_unpack=True)
    assert exc1.value.code == "NETWORK_ERROR" and "HTTP 500" in str(exc1.value)

    # 1b) HTTP 429 keeps its own code.
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f1b.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)
    client.http_status_override[part_url] = 429
    with pytest.raises(GofileError) as exc1b:
        pack.pack_download(client, code, tmp_path / "p1b", direct_unpack=True)
    assert exc1b.value.code == "RATE_LIMIT"

    # 1c) A transient store error is replayed within the retry budget and then succeeds.
    client = DirectUnpackClient()
    client.retries = 2
    src1c, code, _m = _upload_pack(client, tmp_path, name="f1c.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)
    body = client.http_blobs[part_url]
    calls = {"n": 0}

    def _flaky(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url != part_url:
            return None
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResp(503, b"", {"Retry-After": "0"})
        return FakeResp(200, body, {})

    client.get_hook = _flaky
    res1c = pack.pack_download(client, code, tmp_path / "p1c", direct_unpack=True)
    assert res1c["ok"] is True and calls["n"] == 2
    assert (tmp_path / "p1c" / "f1c.bin").read_bytes() == src1c.read_bytes()

    # 1d) With parity, a part the store never serves is healed and reported as a warning.
    client = DirectUnpackClient()
    src1d, code, _m = _upload_pack(client, tmp_path, name="f1d.bin", parity_shards=1)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)
    client.http_status_override[part_url] = 500
    res1d = pack.pack_download(client, code, tmp_path / "p1d", direct_unpack=True)
    assert res1d["ok"] is True and res1d["recovered_shards"] == 1
    assert res1d["warnings"] and "healed from parity" in res1d["warnings"][0]
    assert (tmp_path / "p1d" / "f1d.bin").read_bytes() == src1d.read_bytes()

    # 1e) HTTP 403/404 are access / not-found errors, never "corrupt pack".
    for denied_status, denied_code in ((403, "ACCESS_DENIED"), (404, "NOT_FOUND")):
        client = DirectUnpackClient()
        _src, denied_id, _m = _upload_pack(
            client, tmp_path, name=f"f1e{denied_status}.bin", parity_shards=0
        )
        part_url = next(url for url in _pack_part_urls(client, denied_id).values() if "part" in url)
        client.http_status_override[part_url] = denied_status
        with pytest.raises(GofileError) as exc1e:
            pack.pack_download(
                client, denied_id, tmp_path / f"p1e{denied_status}", direct_unpack=True
            )
        assert exc1e.value.code == denied_code and exc1e.value.http_status == denied_status

    # 1f) A deadline during a part fetch keeps its own code when parity cannot cover it.
    client = DirectUnpackClient()
    _src, deadline_id, _m = _upload_pack(client, tmp_path, name="f1f.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, deadline_id).values() if "part" in url)

    def _deadline(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url == part_url:
            raise GofileError("DEADLINE", "deadline exceeded")
        return None

    client.get_hook = _deadline
    with pytest.raises(GofileError) as exc1f:
        pack.pack_download(client, deadline_id, tmp_path / "p1f", direct_unpack=True)
    assert exc1f.value.code == "DEADLINE"

    # 1g) With parity, a denied part is healed and reported as a warning.
    client = DirectUnpackClient()
    src1g, healed_id, _m = _upload_pack(client, tmp_path, name="f1g.bin", parity_shards=1)
    part_url = next(url for url in _pack_part_urls(client, healed_id).values() if "part" in url)
    client.http_status_override[part_url] = 403
    res1g = pack.pack_download(client, healed_id, tmp_path / "p1g", direct_unpack=True)
    assert res1g["ok"] is True and res1g["recovered_shards"] == 1
    assert (tmp_path / "p1g" / "f1g.bin").read_bytes() == src1g.read_bytes()

    # 2) Part payload larger than the manifest entry.
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f2.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, b"X" * (1024 * 1024 + 64), {}) if url == part_url else None
    )
    with pytest.raises(GofileError, match="exceed parity"):
        pack.pack_download(client, code, tmp_path / "p2", direct_unpack=True)

    # 3) Corrupt part payload (SHA-256 mismatch).  Select the full-size first
    # part explicitly: concurrent uploads may insert later parts in any order.
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f3.bin", parity_shards=0)
    part_url = next(
        url for name, url in _pack_part_urls(client, code).items() if name.endswith(".part.000000")
    )
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, b"Z" * 4096, {}) if url == part_url else None
    )
    with pytest.raises(GofileError, match="exceed parity"):
        pack.pack_download(client, code, tmp_path / "p3", direct_unpack=True)

    # 4) Transport failure (requests.RequestException).
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f4.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)

    def _raise_request(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url == part_url:
            raise requests.RequestException("boom")
        return None

    client.get_hook = _raise_request
    with pytest.raises(GofileError) as exc4:
        pack.pack_download(client, code, tmp_path / "p4", direct_unpack=True)
    assert exc4.value.code == "NETWORK_ERROR"

    # 5) Unexpected exception -> fatal worker error, partial file removed.
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f5.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)

    def _raise_fatal(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url == part_url:
            raise RuntimeError("fatal")
        return None

    client.get_hook = _raise_fatal
    out5 = tmp_path / "p5"
    with pytest.raises(RuntimeError):
        pack.pack_download(client, code, out5, direct_unpack=True)
    assert not (out5 / "data.bin").exists()

    # 6) An empty chunk in the stream is skipped.
    client = DirectUnpackClient()
    src6, code6, _m6 = _upload_pack(client, tmp_path, name="f6.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code6).values() if "part" in url)
    body = client.http_blobs[part_url]
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, body, {}, chunks=[b"", body]) if url == part_url else None
    )
    res6 = pack.pack_download(client, code6, tmp_path / "p6", direct_unpack=True)
    assert res6["ok"] is True
    assert (tmp_path / "p6" / "f6.bin").read_bytes() == src6.read_bytes()


def test_pack_direct_unpack_worker_early_exit(tmp_path: Path) -> None:
    """A fatal worker error stops the remaining parts of the same pack."""
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="w.bin", parity_shards=0)
    urls = _pack_part_urls(client, code)
    first_url = next(url for name, url in urls.items() if ".part.000000" in name)

    def _raise_fatal(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url == first_url:
            raise RuntimeError("fatal-first")
        return None

    client.get_hook = _raise_fatal
    with pytest.raises(RuntimeError):
        pack.pack_download(client, code, tmp_path / "wout", workers=1, direct_unpack=True)


def test_pack_direct_unpack_manifest_tampering(tmp_path: Path) -> None:
    # 1) Reassembled SHA-256 mismatch.
    client = DirectUnpackClient()
    _src, code, manifest_url = _upload_pack(client, tmp_path, name="t1.bin", parity_shards=0)
    doc = _read_manifest(client, manifest_url)
    doc["sha256"] = "0" * 64
    _write_manifest(client, manifest_url, doc)
    with pytest.raises(GofileError, match="failed SHA-256 verification"):
        pack.pack_download(client, code, tmp_path / "t1", direct_unpack=True)

    # 2) Merkle root mismatch.
    client = DirectUnpackClient()
    _src, code, manifest_url = _upload_pack(client, tmp_path, name="t2.bin", parity_shards=0)
    doc = _read_manifest(client, manifest_url)
    doc["merkle_sha256"] = "1" * 64
    _write_manifest(client, manifest_url, doc)
    with pytest.raises(GofileError, match="Merkle root mismatch"):
        pack.pack_download(client, code, tmp_path / "t2", direct_unpack=True)

    # 3) Manifest without a Merkle root still verifies.
    client = DirectUnpackClient()
    src3, code3, manifest_url = _upload_pack(client, tmp_path, name="t3.bin", parity_shards=0)
    doc = _read_manifest(client, manifest_url)
    doc.pop("merkle_sha256", None)
    _write_manifest(client, manifest_url, doc)
    res3 = pack.pack_download(client, code3, tmp_path / "t3", direct_unpack=True)
    assert res3["ok"] is True
    assert (tmp_path / "t3" / "t3.bin").read_bytes() == src3.read_bytes()

    # 4) Parity block that no longer matches the healed shard.
    client = DirectUnpackClient()
    _src, code, manifest_url = _upload_pack(client, tmp_path, name="t4.bin", parity_shards=2)
    doc = _read_manifest(client, manifest_url)
    parity_url = next(
        str(entry["link"])
        for entry in client.folders[code]["children"].values()
        if ".parity." in str(entry["name"])
    )
    forged = b"F" * (1024 * 1024)
    client.http_blobs[parity_url] = forged
    for entry in doc["parity"]:
        if str(entry["name"]) in parity_url:
            entry["sha256"] = hashlib.sha256(forged).hexdigest()
    _write_manifest(client, manifest_url, doc)
    _drop_remote(client, code, ".part.000000")
    with pytest.raises(GofileError, match="healed shard failed SHA-256"):
        pack.pack_download(client, code, tmp_path / "t4", workers=2, direct_unpack=True)


def test_pack_direct_unpack_parity_failures(tmp_path: Path) -> None:
    # 1) Parity block that cannot be fetched: the second parity block still heals the data.
    client = DirectUnpackClient()
    src1, code, _m = _upload_pack(client, tmp_path, name="q1.bin", parity_shards=2)
    parity_url = next(
        str(entry["link"])
        for entry in client.folders[code]["children"].values()
        if ".parity." in str(entry["name"])
    )
    client.http_status_override[parity_url] = 500
    _drop_remote(client, code, ".part.000000")
    res1 = pack.pack_download(client, code, tmp_path / "q1", workers=2, direct_unpack=True)
    assert res1["recovered_shards"] == 1
    assert (tmp_path / "q1" / "q1.bin").read_bytes() == src1.read_bytes()

    # 2) Parity block whose payload no longer matches the manifest digest.
    client = DirectUnpackClient()
    src2, code2, _m2 = _upload_pack(client, tmp_path, name="q2.bin", parity_shards=2)
    parity_url = next(
        str(entry["link"])
        for entry in client.folders[code2]["children"].values()
        if ".parity." in str(entry["name"])
    )
    client.http_blobs[parity_url] = b"P" * (1024 * 1024)
    _drop_remote(client, code2, ".part.000000")
    res2 = pack.pack_download(
        client2 := client, code2, tmp_path / "q2", workers=2, direct_unpack=True
    )
    assert res2["recovered_shards"] == 1
    assert (tmp_path / "q2" / "q2.bin").read_bytes() == src2.read_bytes()
    assert client2 is client


def test_pack_fallback_download_path(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    sign_kp = signing.generate_ed25519_keypair()
    src, code, _m = _upload_pack(
        client, tmp_path, name="fb.bin", parity_shards=0, sign_private_key=sign_kp["private_key"]
    )
    out = tmp_path / "fb"
    progress: list[tuple[int, int]] = []
    res = pack.pack_download(
        client,
        code,
        out,
        direct_unpack=True,
        verify_pubkey=sign_kp["public_key"],
        progress_callback=lambda done, total: progress.append((done, total)),
    )
    assert res["ok"] is True and res["zero_temp_disk"] is False
    assert (out / "fb.bin").read_bytes() == src.read_bytes()
    assert progress
    with pytest.raises(GofileError, match="already exists"):
        pack.pack_download(client, code, out, direct_unpack=True)


# --------------------------------------------------------------------------------------
# repo.py
# --------------------------------------------------------------------------------------


def test_repo_remote_helpers_and_pagination(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    end = time.monotonic() + 30
    assert repo._read_remote_bytes(client, {"_inline_bytes": b"inline"}, end) == b"inline"

    src = tmp_path / "obj.bin"
    src.write_bytes(b"payload")
    client.upload(src, folder_id="root1")
    meta = next(iter(client.folders["root1"]["children"].values()))
    client.http_status_override[str(meta["link"])] = 500
    with pytest.raises(GofileError, match="Repo object HTTP"):
        repo._read_remote_bytes(client, meta, end)
    del client.http_status_override[str(meta["link"])]

    # An empty chunk in the object stream is skipped.
    body = client.http_blobs[str(meta["link"])]
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, body, {}, chunks=[b"", body]) if url == str(meta["link"]) else None
    )
    assert repo._read_remote_bytes(client, meta, end) == body
    client.get_hook = None

    with pytest.raises(GofileError, match="owned Gofile folder"):
        repo._list_folder_all(client, "missing-folder", end)

    class PagedClient(InMemoryGofileRepoClient):
        def info(
            self, code: str, page: int = 1, page_size: int = 1000, **kw: Any
        ) -> dict[str, Any]:
            if page == 1:
                children = {
                    f"c{i}": {"id": f"c{i}", "name": f"f{i}", "type": "file"} for i in range(1000)
                }
                return {
                    "data": {"type": "folder", "children": children},
                    "metadata": {"hasNextPage": True},
                }
            return {
                "data": {
                    "type": "folder",
                    "children": {"z": {"id": "z", "name": "zz", "type": "file"}},
                },
                "metadata": {"hasNextPage": False},
            }

    paged = PagedClient()
    dirs, files = repo._list_folder_all(paged, "root1", end)
    assert len(files) == 1001

    class OddClient(InMemoryGofileRepoClient):
        def info(
            self, code: str, page: int = 1, page_size: int = 1000, **kw: Any
        ) -> dict[str, Any]:
            return {
                "data": {
                    "type": "folder",
                    "children": {
                        "a": {"id": "a", "name": "same", "type": "file"},
                        "a2": {"id": "a", "name": "same", "type": "file"},
                        "b": {"id": 7, "name": "bad", "type": "file"},
                        "c": {"id": "c", "name": "weird", "type": "socket"},
                    },
                },
                "metadata": {"hasNextPage": False},
            }

    odd = OddClient()
    _dirs, odd_files = repo._list_folder_all(odd, "root1", end)
    assert list(odd_files) == ["same"]


def test_repo_config_version_and_snapshot_lookup(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    repo.repo_init(client, "root1", encrypted=False)
    cfg_item = next(
        entry
        for entry in client.folders["root1"]["children"].values()
        if entry["name"] == repo.REPO_CONFIG_NAME
    )
    doc = json.loads(client.http_blobs[str(cfg_item["link"])].decode("utf-8"))
    doc["repo_version"] = 99
    client.http_blobs[str(cfg_item["link"])] = json.dumps(doc).encode("utf-8")
    with pytest.raises(GofileError, match="gft-repo.json version"):
        repo.repo_snapshots(client, "root1")

    fresh = InMemoryGofileRepoClient()
    repo.repo_init(fresh, "root1", encrypted=False)
    with pytest.raises(GofileError, match="Snapshot not found"):
        repo.repo_restore(fresh, "root1", "latest", tmp_path / "none")


def test_repo_backup_upload_failure_and_restore_failures(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    repo.repo_init(client, "root1", encrypted=False)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.bin").write_bytes(b"A" * 5000)
    (src / "b.bin").write_bytes(b"B" * 5000)

    client.upload_error = RuntimeError("upload failed")
    with pytest.raises(RuntimeError):
        repo.repo_backup(
            client, src, "root1", workers=1, min_chunk=1024, avg_chunk=2048, max_chunk=4096
        )
    client.upload_error = None

    backup = repo.repo_backup(client, src, "root1", min_chunk=1024, avg_chunk=2048, max_chunk=4096)
    snap_id = str(backup["snapshot_id"])

    # Missing chunk -> integrity error.
    obj_folder = _objects_folder(client)
    chunk_key = next(iter(client.folders[obj_folder]["children"]))
    chunk_link = str(client.folders[obj_folder]["children"][chunk_key]["link"])
    del client.folders[obj_folder]["children"][chunk_key]
    with pytest.raises(GofileError, match="Missing repository chunk"):
        repo.repo_restore(client, "root1", snap_id, tmp_path / "r_missing")

    # Corrupt chunk payload -> integrity error.
    client.folders[obj_folder]["children"][chunk_key] = {
        "id": chunk_key,
        "name": Path(chunk_link).name,
        "type": "file",
        "size": 5000,
        "md5": "0" * 32,
        "link": chunk_link,
        "canAccess": True,
    }
    client.http_blobs[chunk_link] = b"C" * 5000
    with pytest.raises(GofileError, match="Corrupt repository chunk"):
        repo.repo_restore(client, "root1", snap_id, tmp_path / "r_corrupt")

    # Non-snapshot files inside the snapshot folder are ignored.
    stray = tmp_path / "stray.txt"
    stray.write_bytes(b"stray")
    client.upload(stray, folder_id=_snapshots_folder(client))
    snaps = repo.repo_snapshots(client, "root1")
    assert snaps["count"] >= 1
    chk = repo.repo_check(client, "root1")
    assert chk["snapshots_checked"] >= 1


def _objects_folder(client: Any) -> str:
    for key, entry in client.folders["root1"]["children"].items():
        if entry["name"] == repo.OBJECTS_DIR_NAME:
            return str(key)
    raise AssertionError("objects folder missing")


def _snapshots_folder(client: Any) -> str:
    for key, entry in client.folders["root1"]["children"].items():
        if entry["name"] == repo.SNAPSHOTS_DIR_NAME:
            return str(key)
    raise AssertionError("snapshot folder missing")


def test_repo_restore_tampered_snapshot_and_empty_tree(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    repo.repo_init(client, "root1", encrypted=False)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.bin").write_bytes(b"A" * 5000)
    backup = repo.repo_backup(client, src, "root1", min_chunk=1024, avg_chunk=2048, max_chunk=4096)
    snap_folder = _snapshots_folder(client)
    snap_entry = next(
        entry
        for entry in client.folders[snap_folder]["children"].values()
        if str(entry["name"]).endswith(repo.SNAPSHOT_SUFFIX)
    )
    snap_url = str(snap_entry["link"])
    doc = json.loads(client.http_blobs[snap_url].decode("utf-8"))
    doc["files"][0]["sha256"] = "0" * 64
    doc["directories"] = [""]
    client.http_blobs[snap_url] = json.dumps(doc).encode("utf-8")
    with pytest.raises(GofileError, match="Restored file failed SHA-256"):
        repo.repo_restore(client, "root1", str(backup["snapshot_id"]), tmp_path / "tampered")

    # A snapshot that references no chunks at all (empty tree) skips the fetch phase.
    client2 = InMemoryGofileRepoClient()
    repo.repo_init(client2, "root1", encrypted=False)
    empty_src = tmp_path / "empty_src"
    empty_src.mkdir()
    (empty_src / "zero.bin").write_bytes(b"")
    repo.repo_backup(client2, empty_src, "root1", min_chunk=1024, avg_chunk=2048, max_chunk=4096)
    res = repo.repo_restore(client2, "root1", "latest", tmp_path / "empty_out")
    assert res["restored_files"] == 1
    assert (tmp_path / "empty_out" / "zero.bin").read_bytes() == b""


def test_repo_concurrent_chunk_failures(tmp_path: Path) -> None:
    # Two chunk uploads that fail at the same time exercise the error bookkeeping.
    # Two workers over ten chunks keep queued chunks behind the failing pair, so the
    # "an error is already recorded" early return does not depend on thread timing.
    client = InMemoryGofileRepoClient()
    repo.repo_init(client, "root1", encrypted=False)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.bin").write_bytes(b"A" * 20000)
    (src / "b.bin").write_bytes(b"B" * 20000)
    client.upload_barrier = _Rendezvous(2)
    client.upload_error = RuntimeError("chunk upload failed")
    with pytest.raises(RuntimeError, match="chunk upload failed"):
        repo.repo_backup(
            client, src, "root1", workers=2, min_chunk=1024, avg_chunk=2048, max_chunk=4096
        )
    client.upload_barrier = None
    client.upload_error = None

    # Two chunk downloads that fail at the same time abort the restore.
    client2 = InMemoryGofileRepoClient()
    repo.repo_init(client2, "root1", encrypted=False)
    backup = repo.repo_backup(client2, src, "root1", min_chunk=1024, avg_chunk=2048, max_chunk=4096)
    obj_folder = _objects_folder(client2)
    chunk_links = {str(entry["link"]) for entry in client2.folders[obj_folder]["children"].values()}
    barrier = _Rendezvous(2)

    def _fail(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url in chunk_links:
            barrier.wait(timeout=15)
            raise RuntimeError("chunk fetch failed")
        return None

    client2.get_hook = _fail
    with pytest.raises(RuntimeError, match="chunk fetch failed"):
        repo.repo_restore(client2, "root1", str(backup["snapshot_id"]), tmp_path / "rf", workers=2)


def test_repo_check_missing_referenced_chunk(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    repo.repo_init(client, "root1", encrypted=False)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.bin").write_bytes(b"A" * 5000)
    repo.repo_backup(client, src, "root1", min_chunk=1024, avg_chunk=2048, max_chunk=4096)
    obj_folder = _objects_folder(client)
    chunk_key = next(iter(client.folders[obj_folder]["children"]))
    del client.folders[obj_folder]["children"][chunk_key]
    with pytest.raises(GofileError, match="missing 1 referenced chunks"):
        repo.repo_check(client, "root1")


# --------------------------------------------------------------------------------------
# archive.py
# --------------------------------------------------------------------------------------


def test_archive_unsupported_compression_and_truncated_tar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "s"
    src.mkdir()
    (src / "a.txt").write_bytes(b"data")
    with pytest.raises(GofileError, match="Unsupported archive compression"):
        archive.build_deterministic_archive(src, tmp_path / "out.tar", compression="bz2")

    broken = tmp_path / "broken.tar"
    broken.write_bytes(_tar_header("a.txt", 100) + b"short" + b"\0" * (1024 - 517))

    class _TruncatedTarSource:
        """Expose only five payload bytes for a member whose header declares 100."""

        def __init__(self, path: Path) -> None:
            self._path = path
            self._fh: Any = None

        def __enter__(self) -> "_TruncatedTarSource":
            self._fh = self._path.open("rb")
            return self

        def __exit__(self, *args: object) -> None:
            if self._fh is not None:
                self._fh.close()

        def seek(self, offset: int, whence: int = 0) -> int:
            return self._fh.seek(offset, whence)

        def tell(self) -> int:
            return self._fh.tell()

        def read(self, size: int = -1) -> bytes:
            pos = self._fh.tell()
            if pos >= 512 and size is not None and size > 1:
                return self._fh.read(min(size, max(0, 517 - pos)))
            return self._fh.read(size)

    monkeypatch.setattr(archive, "open_source", lambda path: _TruncatedTarSource(Path(path)))
    with pytest.raises(GofileError, match="Truncated tar data"):
        archive.build_tar_index(broken)


def _tar_header(name: str, size: int) -> bytes:
    """Build a single POSIX tar header that declares `size` bytes of payload."""
    header = bytearray(b"\0" * 512)
    header[0 : len(name)] = name.encode("utf-8")
    header[100:108] = b"0000644\x00"
    header[108:116] = b"0000000\x00"
    header[116:124] = b"0000000\x00"
    header[124:136] = ("%011o\x00" % size).encode("ascii")
    header[136:148] = b" " * 12
    header[148:156] = b" " * 8
    header[156:157] = b"0"
    header[257:263] = b"ustar\x00"
    header[263:265] = b"00"
    checksum = sum(header)
    header[148:156] = ("%06o\x00 " % checksum).encode("ascii")
    return bytes(header)


def _upload_indexed_archive(client: Any, tmp_path: Path, *, empty_member: bool = False) -> Any:
    src = tmp_path / "proj"
    (src / "pkg").mkdir(parents=True, exist_ok=True)
    (src / "pkg" / "mod.py").write_bytes(b"VALUE = 42\n" * 100)
    if empty_member:
        (src / "empty.txt").write_bytes(b"")
    return archive.archive_upload(
        client, src, folder_id="root1", compression="none", with_index=True
    )


def test_archive_extract_member_error_branches(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    client.folders["noindex"] = {
        "id": "noindex",
        "name": "noindex",
        "type": "folder",
        "children": {},
    }
    with pytest.raises(GofileError, match="does not contain a `.gftidx.json`"):
        archive.archive_extract_member(client, "noindex", "pkg/mod.py", tmp_path / "x1")

    # A folder holding several indexed archives is ambiguous, not empty.
    client.folders["two"] = {
        "id": "two",
        "name": "two",
        "type": "folder",
        "children": {
            "i1": {
                "id": "i1",
                "type": "file",
                "name": "a.tar.gftidx.json",
                "link": "https://store.invalid/i1",
            },
            "i2": {
                "id": "i2",
                "type": "file",
                "name": "b.tar.gftidx.json",
                "link": "https://store.invalid/i2",
            },
        },
    }
    with pytest.raises(GofileError) as exc_two:
        archive.archive_extract_member(client, "two", "pkg/mod.py", tmp_path / "x1b")
    assert exc_two.value.code == "INVALID_INPUT"
    assert "2 `.gftidx.json` indexes" in str(exc_two.value)
    assert "a.tar.gftidx.json, b.tar.gftidx.json" in str(exc_two.value)

    _upload_indexed_archive(client, tmp_path)
    index_url = next(
        str(entry["link"])
        for entry in client.folders["root1"]["children"].values()
        if str(entry["name"]).endswith(".gftidx.json")
    )
    next(
        str(entry["link"])
        for entry in client.folders["root1"]["children"].values()
        if str(entry["name"]).endswith(".tar")
    )

    client.http_status_override[index_url] = 500
    with pytest.raises(GofileError, match="Archive index fetch failed with HTTP 500"):
        archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "x2")
    del client.http_status_override[index_url]

    # A client without a token registers a fresh account first.
    client.token = ""
    res = archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "x2b")
    assert res["ok"] is True and client.token == "tok-fresh"

    # The indexed tar itself is missing from the remote folder.
    tar_key = next(
        key
        for key, entry in client.folders["root1"]["children"].items()
        if str(entry["name"]).endswith(".tar")
    )
    del client.folders["root1"]["children"][tar_key]
    with pytest.raises(GofileError, match="Indexed tar archive not found"):
        archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "x3")


def test_archive_extract_member_range_failures(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    _upload_indexed_archive(client, tmp_path)
    tar_url = next(
        str(entry["link"])
        for entry in client.folders["root1"]["children"].values()
        if str(entry["name"]).endswith(".tar")
    )
    body = client.http_blobs[tar_url]

    # 1) The server ignores the Range header and answers with 200.
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, body, {}) if url == tar_url and "Range" in headers else None
    )
    with pytest.raises(GofileError, match="Archive member range fetch failed with HTTP 200"):
        archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "r1")

    # 2) The Range response is truncated.
    client.get_hook = lambda url, headers, kw: (
        FakeResp(206, body[:16], {}) if url == tar_url and "Range" in headers else None
    )
    with pytest.raises(GofileError, match="Truncated HTTP Range member payload"):
        archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "r2")

    # 3) The extracted bytes no longer match the recorded digest.
    client.get_hook = None
    index_url = next(
        str(entry["link"])
        for entry in client.folders["root1"]["children"].values()
        if str(entry["name"]).endswith(".gftidx.json")
    )
    index_doc = json.loads(client.http_blobs[index_url].decode("utf-8"))
    offset = int(index_doc["members"]["pkg/mod.py"]["offset"])
    tampered = bytearray(client.http_blobs[tar_url])
    tampered[offset : offset + 8] = b"XXXXXXXX"
    client.http_blobs[tar_url] = bytes(tampered)
    with pytest.raises(GofileError, match="failed SHA-256 verification"):
        archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "r3")

    # 4) An empty chunk inside the Range stream is skipped.
    client2 = InMemoryGofileRepoClient()
    _upload_indexed_archive(client2, tmp_path)
    tar_url2 = next(
        str(entry["link"])
        for entry in client2.folders["root1"]["children"].values()
        if str(entry["name"]).endswith(".tar")
    )
    body2 = client2.http_blobs[tar_url2]

    def _ranged_empty(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url != tar_url2 or "Range" not in headers:
            return None
        lo_s, hi_s = str(headers["Range"])[6:].split("-", 1)
        lo, hi = int(lo_s), int(hi_s)
        sl = body2[lo : hi + 1]
        return FakeResp(206, sl, {}, chunks=[b"", sl])

    client2.get_hook = _ranged_empty
    res = archive.archive_extract_member(client2, "root1", "pkg/mod.py", tmp_path / "r4")
    assert res["ok"] is True


def test_archive_extract_member_zero_length_member(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    _upload_indexed_archive(client, tmp_path, empty_member=True)
    res = archive.archive_extract_member(client, "root1", "empty.txt", tmp_path / "zero")
    assert res["ok"] is True and res["size"] == 0
    assert (tmp_path / "zero" / "empty.txt").read_bytes() == b""


# --------------------------------------------------------------------------------------
# download.py / download_worker.py / sync.py / dedup.py
# --------------------------------------------------------------------------------------


def test_download_mixin_dry_run_refresh_and_collision(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    client.retries = 0
    src = tmp_path / "d.bin"
    src.write_bytes(b"download-me" * 100)
    client.upload(src, folder_id="root1")

    out = tmp_path / "dl"
    planned = client.download("root1", out, dry_run=True)
    assert planned and planned[0]["planned"] is True

    # The first request is answered with 401 so the refresh callback runs.
    file_url = next(str(entry["link"]) for entry in client.folders["root1"]["children"].values())
    state = {"first": True}

    def _unauthorized(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url == file_url and state["first"]:
            state["first"] = False
            return FakeResp(401, b"", {})
        return None

    client.get_hook = _unauthorized
    res = client.download("root1", out, refresh_links=True)
    assert res and res[0]["ok"] is True
    assert (out / "d.bin").read_bytes() == src.read_bytes()

    # A colliding destination is rejected before any transfer starts.
    (out / "d.bin").write_bytes(b"other")
    clash = client.download("root1", out)
    assert clash and clash[0]["ok"] is False
    assert clash[0]["error"]["code"] == "COLLISION"

    # Resumable segmented downloads persist their segment bitmap.
    seg_client = DirectUnpackClient()
    seg_client.retries = 0
    payload = tmp_path / "seg.bin"
    payload.write_bytes(os.urandom(300_000))
    seg_client.upload(payload, folder_id="root1")
    seg_out = tmp_path / "seg_out"
    seg = seg_client.download("root1", seg_out, segments=2, resume_segments=True)
    assert seg and seg[0]["ok"] is True
    assert (seg_out / "seg.bin").read_bytes() == payload.read_bytes()

    # Two remote files whose names only differ in case collide during planning.
    case_client = DirectUnpackClient()
    case_client.retries = 0
    upper = tmp_path / "Upper.bin"
    upper.write_bytes(b"upper")
    lower = tmp_path / "upper.bin"
    lower.write_bytes(b"lower")
    case_client.upload(upper, folder_id="root1")
    case_client.upload(lower, folder_id="root1")
    with pytest.raises(GofileError, match="collide"):
        case_client.download("root1", tmp_path / "case_out")


def test_download_worker_bitmap_validation(tmp_path: Path) -> None:
    size = 32
    ranges = [(0, 9), (10, 19)]
    store = SafeStore(tmp_path, {"name": "f.bin"})
    with store:
        fd = store.open_rw_fd(".part")
        try:
            os.ftruncate(fd, size)
            os.pwrite(fd, b"0123456789" * 3 + b"Z", 0)
            # Corrupt bitmap payload -> ignored.
            with store.open(".part.gftseg", "wb") as fh:
                fh.write(b"{not json")
            assert download_worker._load_verified_bitmap(store, fd, size, ranges) == {}

            # Structurally valid but mismatching bitmap -> ignored.
            with store.open(".part.gftseg", "wb") as fh:
                fh.write(
                    json.dumps({"size": 999, "ranges": [[0, 9], [10, 19]], "done": {}}).encode()
                )
            assert download_worker._load_verified_bitmap(store, fd, size, ranges) == {}

            # Unknown keys, out-of-range indices and wrong digests are skipped.
            good = hashlib.sha256(b"0123456789").hexdigest()
            with store.open(".part.gftseg", "wb") as fh:
                fh.write(
                    json.dumps(
                        {
                            "size": size,
                            "ranges": [[0, 9], [10, 19]],
                            "done": {"x": good, "9": good, "0": "0" * 64, "1": good},
                        }
                    ).encode()
                )
            verified = download_worker._load_verified_bitmap(store, fd, size, ranges)
            assert verified == {"1": good}
        finally:
            os.close(fd)


def test_sync_push_dry_run_reports_hash_cache(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "s"
    src.mkdir()
    (src / "a.txt").write_bytes(b"hello sync cache")
    db_path = tmp_path / "hashes.sqlite3"
    res = sync.sync_push(client, src, "root1", dry_run=True, hash_cache=db_path)
    assert res["dry_run"] is True and res["to_upload"] == 1
    assert res["hash_cache"]["cache_hits"] == 0 and res["hash_cache"]["cache_misses"] == 1


def test_dedup_keep_strategy_validation(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    with pytest.raises(GofileError, match="keep"):
        dedup.dedup_folder(client, "root1", keep="bogus")

    a = tmp_path / "a.txt"
    a.write_bytes(b"same-content")
    b = tmp_path / "b.txt"
    b.write_bytes(b"same-content")
    client.upload(a, folder_id="root1")
    client.upload(b, folder_id="root1")
    res = dedup.dedup_folder(client, "root1", keep="newest")
    assert res["duplicate_files"] == 1
    assert res["keep"] == "newest"
