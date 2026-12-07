"""Comprehensive test suite for all gofile-tool 0.2.3 architectural upgrades and capabilities."""

import asyncio
import hashlib
import http.server
import io
import os
import re
import socketserver
import threading
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from gofile_tool import Gofile, GofileError, __version__
from gofile_tool.api.quota import compute_quota
from gofile_tool.authentication.provider import AutoTokenProvider, build_token_provider
from gofile_tool.authentication.quickjs_provider import QuickJSTokenProvider
from gofile_tool.cli.engine import run as cli_run
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.jobs.download_queue import DownloadQueue
from gofile_tool.jobs.journal import SQLiteJournal, job_status, open_journal
from gofile_tool.jobs.reconcile import reconcile_upload_job
from gofile_tool.transfers.crypto import decrypt_file
from gofile_tool.transfers.upload_plan import plan_upload
from gofile_tool.transfers.upload_regions import probe_fastest_region


def test_version_is_034() -> None:
    assert __version__ == "0.3.4"


def test_quickjs_and_auto_token_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("quickjs")
    fake_script = "var wt = ''; function generateWT(data) { return 'qjs_wt_' + data.slice(0, 6); }"

    class FakeResp:
        status_code = 200
        headers = {"Content-Length": str(len(fake_script))}

        def __enter__(self) -> "FakeResp":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def iter_content(self, chunk_size: int = 65536):  # type: ignore[no-untyped-def]
            yield fake_script.encode("utf-8")

    monkeypatch.setattr("requests.Session.get", lambda self, url, **kw: FakeResp())
    provider = QuickJSTokenProvider()
    wt1 = provider.get("tok123456", timeout=5.0)
    assert wt1.startswith("qjs_wt_")
    assert provider.script_sha256 == hashlib.sha256(fake_script.encode()).hexdigest()
    # Cached hit
    assert provider.get("tok123456", timeout=5.0) == wt1
    provider.invalidate()

    auto = build_token_provider("auto")
    assert isinstance(auto, AutoTokenProvider)
    assert auto.get("tok999999", timeout=5.0).startswith("qjs_wt_")


def test_probe_fastest_region_and_cached_upload(monkeypatch: pytest.MonkeyPatch) -> None:
    delays = {"eu-par": 0.05, "na-phx": 0.01}

    class FakeSession:
        def __enter__(self) -> "FakeSession":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def options(self, url: str, timeout: float = 1.0, allow_redirects: bool = False) -> Any:
            import time

            for region, d in delays.items():
                if region in url:
                    time.sleep(d)
                    break
            else:
                time.sleep(0.08)
            resp = MagicMock()
            resp.status_code = 200
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = None
            return resp

    region, url = probe_fastest_region(FakeSession, timeout=2.0)
    assert region == "na-phx"
    assert "upload-na-phx.gofile.io" in url


def test_zero_litter_locks_and_clean_locks(tmp_path: Path) -> None:
    out = tmp_path / "downloads"
    out.mkdir()
    with SafeStore(out, {"name": "video.mp4"}) as store:
        with store.open(".part", "wb") as fh:
            fh.write(b"payload")
        store.commit()
    # Zero .gft-lock-* files inside destination folder on POSIX!
    if os.name == "posix":
        assert [p.name for p in out.iterdir()] == ["video.mp4"]

    # Legacy .gft-lock-* inside target dir is cleaned when idle
    legacy_lock = out / ".gft-lock-deadbeef"
    legacy_lock.write_bytes(b"")
    env, code, _ = cli_run(["clean-locks", str(out), "--json"])
    assert code == 0 and env["ok"] is True
    assert env["data"]["removed"] >= 1
    assert not legacy_lock.exists()


def test_filtered_empty_dir_pruned_while_genuine_empty_dir_kept(tmp_path: Path) -> None:
    src = tmp_path / "src"
    (src / "docs").mkdir(parents=True)
    (src / "docs" / "readme.md").write_text("doc")
    (src / "pkg").mkdir()
    (src / "pkg" / "mod.py").write_text("x = 1")
    (src / "empty_dir").mkdir()

    plan = plan_upload(src, recursive=True, include="*.py")
    assert [f["path"] for f in plan["files"]] == ["pkg/mod.py"]
    assert "docs" not in plan["directories"]
    assert "pkg" in plan["directories"]
    assert "empty_dir" in plan["directories"]


def test_sqlite_journal_parallel_upload_and_reconcile(tmp_path: Path) -> None:
    src = tmp_path / "tree"
    (src / "sub1").mkdir(parents=True)
    (src / "sub2").mkdir(parents=True)
    (src / "sub1" / "a.txt").write_bytes(b"hello-a")
    (src / "sub2" / "b.txt").write_bytes(b"hello-b")
    job = tmp_path / "job_sqlite"

    folders: dict[str, dict[str, Any]] = {
        "root001": {"id": "root001", "type": "folder", "name": "root", "children": {}}
    }
    files_db: dict[str, dict[str, Any]] = {}
    counter = [0]
    lock = threading.Lock()

    client = Gofile(token="owner-tok", auth_mode="api")

    def fake_request(method: str, path: str, **kw: Any) -> dict[str, Any]:
        assert path == "/contents/createFolder"
        body = kw["json"]
        with lock:
            counter[0] += 1
            fid = f"dir{counter[0]:04d}"
            folder_obj = {
                "id": fid,
                "type": "folder",
                "name": body["folderName"],
                "children": {},
            }
            folders[fid] = folder_obj
            folders[body["parentFolderId"]]["children"][fid] = folder_obj
            return {"status": "ok", "data": {"id": fid}}

    def fake_upload(p: Path, *, folder_id: str, **kw: Any) -> dict[str, Any]:
        raw = Path(p).read_bytes()
        md5 = hashlib.md5(raw, usedforsecurity=False).hexdigest()
        sha = hashlib.sha256(raw).hexdigest()
        with lock:
            counter[0] += 1
            fid = f"fil{counter[0]:04d}"
            fobj = {
                "id": fid,
                "type": "file",
                "name": Path(p).name,
                "size": len(raw),
                "md5": md5,
                "canAccess": True,
                "isFrozen": False,
            }
            files_db[fid] = fobj
            folders[folder_id]["children"][fid] = fobj
            return {
                "ok": True,
                "file_id": fid,
                "size": len(raw),
                "md5": md5,
                "sha256": sha,
                "verified_remote": True,
            }

    def fake_info(code: str, **kw: Any) -> dict[str, Any]:
        if code in folders:
            return {"status": "ok", "data": folders[code], "metadata": {"hasNextPage": False}}
        return {"status": "ok", "data": files_db[code]}

    client.request = fake_request  # type: ignore[method-assign]
    client.upload = fake_upload  # type: ignore[method-assign]
    client.info = fake_info  # type: ignore[method-assign]

    res = client.upload_tree(src, "root001", job, workers=4, journal_backend="sqlite")
    assert res["failed"] == 0 and res["completed"] == 2
    assert (job / "state.sqlite3").is_file()
    snap = job_status(job)
    assert snap["files"]["sub1/a.txt"]["state"] == "done"

    # Simulate crash with inflight upload record that actually landed on remote!
    with open_journal(job, backend="sqlite") as j:
        assert isinstance(j, SQLiteJournal)
        st = j.read()
        assert st is not None
        st["files"]["sub2/b.txt"] = {**st["files"]["sub2/b.txt"], "state": "pending"}
        st["files"]["sub2/b.txt"].pop("id", None)
        st["inflight"] = {"kind": "upload", "path": "sub2/b.txt"}
        j.write(st)

    # Without reconcile, resume refuses replay
    with pytest.raises(GofileError) as exc_info:
        client.upload_tree(src, "root001", job, resume=True, journal_backend="sqlite")
    assert exc_info.value.code == "PARTIAL_FAILURE"

    # Reconcile inspects remote folder, matches (name, size, md5), and promotes to done!
    rec = reconcile_upload_job(client, job, apply=True)
    assert rec["reconciled"] is True and rec["applied"] is True
    assert rec["actions"][0]["path"] == "sub2/b.txt"
    assert rec["actions"][0]["resolution"] == "confirmed_done"

    # Resume now succeeds with zero duplicate uploads!
    before_count = counter[0]
    res_ok = client.upload_tree(src, "root001", job, resume=True, journal_backend="sqlite")
    assert res_ok["failed"] == 0 and res_ok["completed"] == 2
    assert counter[0] == before_count


def test_segmented_range_download_over_loopback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = os.urandom(6 * 1024 * 1024 + 321)  # > 6 MiB to trigger multi-segment Range
    md5 = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    range_hits: list[tuple[int, int]] = []
    hit_lock = threading.Lock()

    class RangeHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            rng = self.headers.get("Range", "")
            m = re.fullmatch(r"bytes=(\d+)-(\d+)", rng)
            if m:
                start, end = int(m.group(1)), int(m.group(2))
                end = min(end, len(payload) - 1)
                chunk = payload[start : end + 1]
                with hit_lock:
                    range_hits.append((start, end))
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
            else:
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

    class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
        allow_reuse_address = True

    with ThreadedTCPServer(("127.0.0.1", 0), RangeHandler) as srv:
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{port}/big.bin"
            monkeypatch.setattr(
                "gofile_tool.transfers.download_worker.trusted_download_url",
                lambda u: u,
            )
            client = Gofile(token="guest-tok", auth_mode="api")
            client.walk = lambda code, **kw: [  # type: ignore[method-assign]
                {
                    "id": "file-1",
                    "name": "big.bin",
                    "size": len(payload),
                    "md5": md5,
                    "link": url,
                }
            ]
            out = tmp_path / "seg_out"
            results = client.download("code1", out, workers=2, segments=3)
            assert len(results) == 1 and results[0]["ok"] is True
            assert results[0].get("segments") == 3
            assert (out / "big.bin").read_bytes() == payload
            assert len(range_hits) == 3
        finally:
            srv.shutdown()


def test_streaming_crypto_encrypt_decrypt_and_tamper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("cryptography")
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


def test_pack_upload_and_pack_download_roundtrip(tmp_path: Path) -> None:
    source = tmp_path / "archive.iso"
    payload = os.urandom(2 * 1024 * 1024 + 500)
    source.write_bytes(payload)

    stored_blobs: dict[str, bytes] = {}
    folder_children: dict[str, dict[str, Any]] = {}
    seq = [0]
    lock = threading.Lock()

    client = Gofile(token="owner-tok", auth_mode="api")

    def fake_manage(action: str, target: Any = None, **kw: Any) -> dict[str, Any]:
        if action == "account":
            return {"status": "ok", "data": {"rootFolder": "rootF"}}
        assert action == "mkdir"
        return {"status": "ok", "data": {"id": "packF", "code": "PACKCODE"}}

    def fake_upload(path: Path, *, folder_id: str = "", public: bool = False) -> dict[str, Any]:
        data = Path(path).read_bytes()
        md5 = hashlib.md5(data, usedforsecurity=False).hexdigest()
        sha = hashlib.sha256(data).hexdigest()
        with lock:
            seq[0] += 1
            fid = f"partid{seq[0]}"
            stored_blobs[fid] = data
            folder_children[fid] = {
                "id": fid,
                "type": "file",
                "name": Path(path).name,
                "size": len(data),
                "md5": md5,
                "link": f"mem://{fid}",
            }
        return {"ok": True, "file_id": fid, "md5": md5, "sha256": sha, "size": len(data)}

    def fake_info(code: str, **kw: Any) -> dict[str, Any]:
        return {
            "status": "ok",
            "data": {
                "id": "packF",
                "code": "PACKCODE",
                "type": "folder",
                "children": folder_children,
            },
        }

    def fake_download(code: str, outdir: Path, **kw: Any) -> list[dict[str, Any]]:
        out = []
        for fid, meta in folder_children.items():
            dst = Path(outdir) / meta["name"]
            dst.write_bytes(stored_blobs[fid])
            out.append({"file": meta["name"], "path": str(dst), "ok": True})
        return out

    client.manage = fake_manage  # type: ignore[method-assign]
    client.upload = fake_upload  # type: ignore[method-assign]
    client.info = fake_info  # type: ignore[method-assign]
    client.download = fake_download  # type: ignore[method-assign]

    up = client.pack_upload(source, chunk_size=1024 * 1024, workers=2)
    assert up["ok"] is True and up["part_count"] == 3

    restored_dir = tmp_path / "restored"
    dl = client.pack_download("PACKCODE", restored_dir, workers=2)
    assert dl["ok"] is True and dl["verified"] is True
    assert (restored_dir / "archive.iso").read_bytes() == payload


def test_sync_push_and_pull_incremental_diff(tmp_path: Path) -> None:
    local = tmp_path / "local_sync"
    local.mkdir()
    (local / "same.txt").write_bytes(b"unchanged")
    (local / "new.txt").write_bytes(b"fresh")
    same_md5 = hashlib.md5(b"unchanged", usedforsecurity=False).hexdigest()

    client = Gofile(token="owner-tok", auth_mode="api")
    uploaded_names: list[str] = []

    def fake_info(code: str, **kw: Any) -> dict[str, Any]:
        return {
            "status": "ok",
            "data": {
                "id": "remoteRoot",
                "type": "folder",
                "children": {
                    "f1": {
                        "id": "f1",
                        "type": "file",
                        "name": "same.txt",
                        "size": 9,
                        "md5": same_md5,
                    }
                },
            },
            "metadata": {"hasNextPage": False},
        }

    def fake_upload(p: Path, **kw: Any) -> dict[str, Any]:
        uploaded_names.append(Path(p).name)
        return {"ok": True, "file_id": "new_id"}

    client.info = fake_info  # type: ignore[method-assign]
    client.upload = fake_upload  # type: ignore[method-assign]

    dry = client.sync_push(local, "remoteRoot", dry_run=True)
    assert dry["skipped"] == 1 and dry["planned_uploads"] == ["new.txt"]
    assert uploaded_names == []

    push = client.sync_push(local, "remoteRoot")
    assert push["skipped"] == 1 and push["uploaded"] == 1
    assert uploaded_names == ["new.txt"]

    # Sync pull skips matching local file and downloads only missing one
    pull_dir = tmp_path / "pull_sync"
    pull_dir.mkdir()
    (pull_dir / "same.txt").write_bytes(b"unchanged")
    new_md5 = hashlib.md5(b"fresh", usedforsecurity=False).hexdigest()
    client.walk = lambda code, **kw: [  # type: ignore[method-assign]
        {"id": "f1", "name": "same.txt", "size": 9, "md5": same_md5, "_parts": []},
        {"id": "f2", "name": "new.txt", "size": 5, "md5": new_md5, "_parts": []},
    ]

    def fake_get_one(f: dict[str, Any], out: Path, *a: Any, **kw: Any) -> dict[str, Any]:
        dst = Path(out) / f["name"]
        dst.write_bytes(b"fresh")
        return {"file": f["name"], "path": str(dst), "ok": True}

    client._get_one = fake_get_one  # type: ignore[method-assign]
    pull = client.sync_pull("remoteRoot", pull_dir)
    assert pull["skipped"] == 1 and pull["downloaded"] == 1
    assert (pull_dir / "new.txt").read_bytes() == b"fresh"


def test_quota_sdk_v2_batch_stdin_verify_and_queue_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Gofile(token="owner-tok", auth_mode="api") as client:
        client.manage = MagicMock(  # type: ignore[method-assign]
            return_value={
                "status": "ok",
                "data": {
                    "id": "acc1",
                    "tier": "standard",
                    "rootFolder": "root1",
                    "statsCurrent": {"storage": 1024, "fileCount": 2, "folderCount": 1},
                    "ipTraffic": {
                        "2026": {"12": {"2": 5_000_000_000}, "11": {"20": 15_000_000_000}}
                    },
                },
            }
        )
        q = compute_quota(client, today=date(2026, 12, 2))
        assert q["ip_traffic_today_bytes"] == 5_000_000_000
        assert q["ip_traffic_30d_bytes"] == 20_000_000_000
        assert q["free_tier_reference_used_pct"] == 20.0

        # Delete accepts an iterable as well as varargs
        client.request = MagicMock(  # type: ignore[method-assign]
            return_value={
                "status": "ok",
                "data": {"id-one": {"status": "ok"}, "id-two": {"status": "ok"}},
            }
        )
        client.delete(["id-one", "id-two"])
        assert client.request.call_args.kwargs["json"]["contentsId"] == "id-one,id-two"

        # SDK v2 helpers delegate cleanly
        client.mkdir("parent1", "sub")
        client.rename("item1", "renamed")
        client.set_attribute("item1", "description", "notes")
        client.copy("item1", "dest1")
        client.move("item1", "dest1")
        client.import_content("shared1")
        client.search("root1", "invoice")
        client.create_direct_link("item1")
        client.update_direct_link("item1", "lnk1", {"expireTime": 0})
        client.delete_direct_link("item1", "lnk1")

    # Verify tri-state matched=None when --sha256 omitted, True when matched
    f = tmp_path / "sample.bin"
    f.write_bytes(b"hello")
    sha = hashlib.sha256(b"hello").hexdigest()
    e1, c1, _ = cli_run(["verify", str(f), "--json"])
    assert c1 == 0 and e1["data"]["matched"] is None
    e2, c2, _ = cli_run(["verify", str(f), "--sha256", sha, "--json"])
    assert c2 == 0 and e2["data"]["matched"] is True

    # Batch `-` stdin support
    monkeypatch.setattr("sys.stdin", io.StringIO("codeA\ncodeB\n"))
    from gofile_tool.cli.extended_commands import read_targets

    assert read_targets("-") == ["codeA", "codeB"]

    # DownloadQueue.drain
    qdir = tmp_path / "qdrain"
    dq = DownloadQueue(qdir)
    dq.add("code1", str(tmp_path / "o1"))
    dq.add("code2", str(tmp_path / "o2"))
    runner = Gofile(token="owner-tok", auth_mode="api")
    runner.download = lambda *a, **kw: [{"ok": True}]  # type: ignore[method-assign]
    summary = dq.drain(runner)
    assert summary["total"] == 2 and summary["completed"] == 2 and summary["failed"] == 0


def test_mcp_030_enhancements(tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    from gofile_tool.integrations.mcp.server import create_server

    read_root = tmp_path / "read"
    dl_root = tmp_path / "dl"
    read_root.mkdir()
    dl_root.mkdir()
    (read_root / "doc.txt").write_bytes(b"mcp-upload-payload")

    # Create SQLite journal inside read_root/j1
    j1 = read_root / "j1"
    with open_journal(j1, backend="sqlite") as sj:
        sj.write(
            {
                "version": 1,
                "binding": "b",
                "directories": {"": "r"},
                "files": {"a": {"state": "done", "id": "f1"}},
                "inflight": None,
            }
        )

    class StubMCPClient:
        def __init__(self, **kw: Any) -> None:
            pass

        def info(
            self, code: str, *, page: int = 1, page_size: int = 100, password: Any = None
        ) -> dict[str, Any]:
            return {
                "data": {"id": code, "type": "folder", "name": "demo", "children": {}},
                "metadata": {"hasNextPage": True, "totalCount": 250},
            }

        def manage(self, action: str, *a: Any, **kw: Any) -> dict[str, Any]:
            return {
                "data": {
                    "id": "acc1",
                    "tier": "standard",
                    "rootFolder": "rootF",
                    "statsCurrent": {"storage": 500, "fileCount": 1, "folderCount": 1},
                    "ipTraffic": {},
                }
            }

        def download(self, code: str, out: Path, **kw: Any) -> list[dict[str, Any]]:
            return [{"ok": True}]

        def upload(self, src: Path, *, folder_id: str, public: bool = False) -> dict[str, Any]:
            return {
                "ok": True,
                "file_id": "up123",
                "size": src.stat().st_size,
                "sha256": "abc",
                "md5": "def",
                "verified_remote": True,
            }

        def require_owner(self) -> None:
            pass

        def walk(self, code: str, **kw: Any) -> list[dict[str, Any]]:
            return [{"id": "f1", "_parts": ["sub"], "name": "doc.txt", "size": 12, "md5": "abc"}]

    srv = create_server(
        read_root,
        download_root=dl_root,
        allow_network=True,
        allow_account=True,
        allow_tree=True,
        allow_upload=True,
        upload_folder_id="scopedFolder99",
        token="SECRET",
        max_plan_files=50_000,
        max_concurrent=4,
        client_factory=StubMCPClient,
    )

    async def exercise() -> None:
        tools = {t.name for t in await srv.list_tools()}
        assert tools == {
            "gofile_plan_upload",
            "gofile_job_status",
            "gofile_info",
            "gofile_tree",
            "gofile_quota",
            "gofile_dedup",
            "gofile_download",
            "gofile_upload",
        }
        tr = await srv.call_tool("gofile_tree", {"content": "abc"})
        assert not tr.is_error and tr.structured_content["data"]["count"] == 1
        # job_dir alias + SQLite journal support!
        js = await srv.call_tool("gofile_job_status", {"job_dir": "j1"})
        assert not js.is_error and js.structured_content["data"]["completed"] == 1

        # Paginated gofile_info
        inf = await srv.call_tool("gofile_info", {"content": "abc", "page": 2, "page_size": 50})
        assert not inf.is_error
        assert inf.structured_content["data"]["pagination"]["page"] == 2
        assert inf.structured_content["data"]["pagination"]["has_next_page"] is True

        # Quota tool
        qt = await srv.call_tool("gofile_quota", {})
        assert not qt.is_error and qt.structured_content["data"]["storage_bytes"] == 500

        # Scoped upload tool
        up = await srv.call_tool("gofile_upload", {"source": "doc.txt"})
        assert not up.is_error
        assert up.structured_content["data"]["folder_id"] == "scopedFolder99"

    asyncio.run(exercise())


def test_token_pool_file_security_rotation_and_pool_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gofile_tool.api.quota import compute_pool_quota
    from gofile_tool.authentication.token_pool import TokenPool, read_token_pool_file

    pool_file = tmp_path / "pool.tokens"
    pool_file.write_text("# primary + fallback\ntok_alpha\ntok_beta\ntok_alpha\n", encoding="utf-8")
    os.chmod(pool_file, 0o644)
    with pytest.raises(GofileError, match="permissions"):
        read_token_pool_file(pool_file)
    os.chmod(pool_file, 0o600)
    tokens = read_token_pool_file(pool_file)
    assert tokens == ["tok_alpha", "tok_beta"]

    pool = TokenPool(tokens)
    assert len(pool) == 2 and pool.current() == "tok_alpha"
    assert pool.rotate("tok_alpha") == "tok_beta"
    assert pool.rotate("tok_beta") == "tok_alpha"

    # Automatic rotation on HTTP 429 RATE_LIMIT in Transport.request
    seen_auth: list[str] = []
    calls = {"n": 0}

    class FakeResp429:
        def __init__(self, status: int, body: dict[str, Any]) -> None:
            self.status_code = status
            self.headers: dict[str, str] = {}
            self._body = body

        def __enter__(self) -> "FakeResp429":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def json(self) -> dict[str, Any]:
            return self._body

    class FakeSess:
        trust_env = True
        proxies: dict[str, str] = {}
        headers: dict[str, str] = {}

        def __enter__(self) -> "FakeSess":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def request(self, method: str, url: str, **kw: Any) -> FakeResp429:
            seen_auth.append(kw["headers"]["Authorization"])
            calls["n"] += 1
            if calls["n"] == 1:
                return FakeResp429(429, {"status": "error-rateLimit"})
            return FakeResp429(200, {"status": "ok", "data": {"id": "acc2"}})

    client = Gofile(token_pool=["tok_one", "tok_two"], auth_mode="api", retries=2)
    monkeypatch.setattr(client, "pause", lambda *a, **k: None)
    monkeypatch.setattr(client, "session", lambda: FakeSess())
    res = client.request("GET", "/accounts/website", website=False)
    assert res["data"]["id"] == "acc2"
    assert seen_auth == ["Bearer tok_one", "Bearer tok_two"]
    client.close()

    # Aggregated pool quota
    class DummyPoolClient:
        def __init__(self, tok: str) -> None:
            self.tok = tok

        def __enter__(self) -> "DummyPoolClient":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def manage(self, action: str) -> dict[str, Any]:
            amt = 1000 if self.tok == "tok_alpha" else 2500
            return {
                "status": "ok",
                "data": {
                    "id": f"id_{self.tok}",
                    "tier": "standard",
                    "rootFolder": f"root_{self.tok}",
                    "statsCurrent": {"storage": amt, "fileCount": 2, "folderCount": 1},
                    "ipTraffic": {"2026": {"12": {"2": amt * 10}}},
                },
            }

    agg = compute_pool_quota(DummyPoolClient, tokens, today=date(2026, 12, 2))
    assert agg["pool_size"] == 2
    assert agg["total_storage_bytes"] == 3500
    assert agg["total_ip_traffic_30d_bytes"] == 35000


def test_persistent_connection_pool_lease_and_close() -> None:
    with Gofile(token="tok", auth_mode="api") as g:
        with g.session() as s1:
            raw1 = s1
        with g.session() as s2:
            raw2 = s2
        assert raw1 is raw2
    assert g._pooled_session is None


def test_zero_disk_pack_upload_slice_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import gofile_tool.transfers.pack as pack_mod

    payload = os.urandom(2 * 1024 * 1024 + 12345)
    src = tmp_path / "big.bin"
    src.write_bytes(payload)

    received_parts: dict[str, bytes] = {}
    part_counter = {"n": 0}

    class FakeUploadResp:
        def __init__(self, data: dict[str, Any]) -> None:
            self.status_code = 200
            self.headers: dict[str, str] = {}
            self._data = data

        def __enter__(self) -> "FakeUploadResp":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def json(self) -> dict[str, Any]:
            return {"status": "ok", "data": self._data}

    class FakeSession:
        def __enter__(self) -> "FakeSession":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def post(self, url: str, data: Any, headers: dict[str, str], **kw: Any) -> FakeUploadResp:
            raw_multipart = data.read()
            m = re.search(rb'filename="([^"]+)"\r\nContent-Type: [^\r\n]+\r\n\r\n', raw_multipart)
            assert m is not None
            fname = m.group(1).decode("utf-8")
            start = m.end()
            end_idx = raw_multipart.rfind(b"\r\n--")
            file_bytes = raw_multipart[start:end_idx]
            received_parts[fname] = file_bytes
            part_counter["n"] += 1
            fid = f"fid_{part_counter['n']}"
            return FakeUploadResp(
                {
                    "id": fid,
                    "name": fname,
                    "size": len(file_bytes),
                    "md5": hashlib.md5(file_bytes, usedforsecurity=False).hexdigest(),
                    "downloadPage": "https://gofile.io/d/PACKZ",
                    "code": "PACKZ",
                }
            )

    client = Gofile(token="owner-tok", auth_mode="api")
    monkeypatch.setattr(client, "session", lambda: FakeSession())
    monkeypatch.setattr(
        client,
        "manage",
        lambda action, *a, **k: (
            {"status": "ok", "data": {"rootFolder": "rootF"}}
            if action == "account"
            else {"status": "ok", "data": {"id": "packFolderId"}}
        ),
    )
    monkeypatch.setattr(
        client,
        "info",
        lambda code, **k: {"status": "ok", "data": {"id": "packFolderId", "code": "PACKZ"}},
    )
    assert pack_mod._can_stream_directly(client) is True
    up = client.pack_upload(src, chunk_size=1024 * 1024, workers=4)
    assert up["ok"] is True and up["part_count"] == 3
    assert "big.bin.part.000000" in received_parts
    assert (
        received_parts["big.bin.part.000000"]
        + received_parts["big.bin.part.000001"]
        + received_parts["big.bin.part.000002"]
        == payload
    )
    client.close()


def test_sync_mirror_and_bidirectional(tmp_path: Path) -> None:
    local = tmp_path / "sync_dir"
    local.mkdir()
    (local / "keep.txt").write_bytes(b"keep-bytes")
    keep_md5 = hashlib.md5(b"keep-bytes", usedforsecurity=False).hexdigest()
    remote_blob = b"from-remote"
    remote_md5 = hashlib.md5(remote_blob, usedforsecurity=False).hexdigest()

    deleted_batches: list[str] = []
    uploaded_files: list[str] = []

    client = Gofile(token="owner-tok", auth_mode="api")
    client.info = lambda code, **kw: {  # type: ignore[method-assign]
        "status": "ok",
        "data": {
            "id": "folderA",
            "type": "folder",
            "children": {
                "k1": {
                    "id": "11111111-1111-1111-1111-111111111111",
                    "type": "file",
                    "name": "keep.txt",
                    "size": len(b"keep-bytes"),
                    "md5": keep_md5,
                },
                "o1": {
                    "id": "22222222-2222-2222-2222-222222222222",
                    "type": "file",
                    "name": "orphan.txt",
                    "size": len(remote_blob),
                    "md5": remote_md5,
                },
            },
        },
        "metadata": {"hasNextPage": False},
    }
    client.delete = lambda *ids: (  # type: ignore[method-assign]
        deleted_batches.extend(ids[0] if ids and isinstance(ids[0], list) else ids)
        or {"status": "ok", "data": {}}
    )
    client.upload = lambda path, **kw: (  # type: ignore[method-assign]
        uploaded_files.append(Path(path).name) or {"ok": True, "file_id": "up1"}
    )

    # Mirror push deletes orphan.txt
    m_res = client.sync_push(local, "folderA", mirror=True)
    assert m_res["skipped"] == 1 and m_res["deleted_remote"] == 1
    assert deleted_batches == ["22222222-2222-2222-2222-222222222222"]

    # Bidirectional pulls orphan.txt to local AND pushes new local_only.txt to remote!
    (local / "local_only.txt").write_bytes(b"new-local")
    client.walk = lambda code, **kw: [  # type: ignore[method-assign]
        {
            "id": "k1",
            "name": "keep.txt",
            "size": len(b"keep-bytes"),
            "md5": keep_md5,
            "_parts": [],
        },
        {
            "id": "o1",
            "name": "orphan.txt",
            "size": len(remote_blob),
            "md5": remote_md5,
            "_parts": [],
        },
    ]

    def fake_get_one(f: dict[str, Any], out_root: Path, verify: bool, **kw: Any) -> dict[str, Any]:
        dst = out_root / f["name"]
        dst.write_bytes(remote_blob)
        return {"ok": True, "file": f["name"], "path": str(dst)}

    client._get_one = fake_get_one  # type: ignore[method-assign]
    bi = client.sync_bidirectional(local, "folderA", workers=2)
    assert bi["downloaded"] == 1 and bi["uploaded"] == 1
    assert (local / "orphan.txt").read_bytes() == remote_blob
    assert uploaded_files == ["local_only.txt"]
    client.close()


def test_archive_upload_download_encrypted_and_safe_tar_extractor(tmp_path: Path) -> None:
    import tarfile

    from gofile_tool.transfers.archive import SafeTarExtractor

    src_dir = tmp_path / "project"
    (src_dir / "sub").mkdir(parents=True)
    (src_dir / "README.md").write_text("hello archive", encoding="utf-8")
    (src_dir / "sub" / "data.bin").write_bytes(b"\x00\x01\x02\x03" * 256)

    stored: dict[str, tuple[str, bytes]] = {}
    client = Gofile(token="owner-tok", auth_mode="api")

    def fake_upload(path: Path, **kw: Any) -> dict[str, Any]:
        p = Path(path)
        raw = p.read_bytes()
        stored["blob"] = (p.name, raw)
        return {
            "ok": True,
            "file_id": "arc1",
            "name": p.name,
            "size": len(raw),
            "code": "ARCCODE",
            "link": "https://gofile.io/d/ARCCODE",
        }

    def fake_download(code: str, outdir: Path, **kw: Any) -> list[dict[str, Any]]:
        fname, raw = stored["blob"]
        dst = Path(outdir) / fname
        dst.write_bytes(raw)
        return [{"ok": True, "file": fname, "path": str(dst)}]

    client.upload = fake_upload  # type: ignore[method-assign]
    client.download = fake_download  # type: ignore[method-assign]

    up = client.archive_upload(src_dir, passphrase="strong-archive-secret")
    assert up["ok"] is True and up["encrypted"] is True and up["file_count"] == 2
    assert stored["blob"][0].endswith(".tar.gz.gftenc")

    # Missing passphrase fails closed
    out_dir = tmp_path / "extracted"
    with pytest.raises(GofileError, match="encrypted"):
        client.archive_download("ARCCODE", out_dir)

    dl = client.archive_download("ARCCODE", out_dir, passphrase="strong-archive-secret")
    assert dl["ok"] is True and dl["decrypted"] is True and dl["extracted_count"] == 2
    assert (out_dir / "README.md").read_text(encoding="utf-8") == "hello archive"
    assert (out_dir / "sub" / "data.bin").read_bytes() == b"\x00\x01\x02\x03" * 256

    # SafeTarExtractor blocks path traversal & symlinks
    evil_tar = tmp_path / "evil.tar.gz"
    with tarfile.open(evil_tar, "w:gz") as tf:
        ti = tarfile.TarInfo(name="../escape.txt")
        ti.size = 4
        tf.addfile(ti, io.BytesIO(b"nope"))
    with pytest.raises(GofileError, match="traversal"):
        SafeTarExtractor.extract_all(evil_tar, tmp_path / "safe_dest")

    sym_tar = tmp_path / "sym.tar.gz"
    with tarfile.open(sym_tar, "w:gz") as tf:
        ti = tarfile.TarInfo(name="bad_link")
        ti.type = tarfile.SYMTYPE
        ti.linkname = "/etc/passwd"
        tf.addfile(ti)
    with pytest.raises(GofileError, match="rejected"):
        SafeTarExtractor.extract_all(sym_tar, tmp_path / "safe_dest2")
    client.close()


def test_stream_upload_and_stream_download_zero_disk_roundtrip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = b"streamed-pipe-payload-" * 5000
    expected_md5 = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    expected_sha = hashlib.sha256(payload).hexdigest()

    captured_upload: dict[str, bytes] = {}

    class FakeUpResp:
        status_code = 200
        headers: dict[str, str] = {}

        def __enter__(self) -> "FakeUpResp":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def json(self) -> dict[str, Any]:
            return {
                "status": "ok",
                "data": {
                    "id": "streamFid",
                    "name": "backup.zst",
                    "size": len(payload),
                    "md5": expected_md5,
                    "downloadPage": "https://gofile.io/d/STRMCODE",
                    "code": "STRMCODE",
                },
            }

    class FakeDlResp:
        status_code = 200
        headers: dict[str, str] = {"Content-Encoding": "identity"}

        def __enter__(self) -> "FakeDlResp":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def iter_content(self, chunk_size: int = 1048576):  # type: ignore[no-untyped-def]
            yield payload[:4096]
            yield payload[4096:]

        def close(self) -> None:
            pass

    class FakeStreamSession:
        def __enter__(self) -> "FakeStreamSession":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def post(self, url: str, data: Any, headers: dict[str, str], **kw: Any) -> FakeUpResp:
            captured_upload["raw"] = b"".join(data)
            return FakeUpResp()

        def get(self, url: str, **kw: Any) -> FakeDlResp:
            return FakeDlResp()

    client = Gofile(token="owner-tok", auth_mode="api")
    monkeypatch.setattr(client, "session", lambda: FakeStreamSession())
    up = client.stream_upload(io.BytesIO(payload), "backup.zst")
    assert up["ok"] is True and up["verified_remote"] is True
    assert up["sha256"] == expected_sha and up["size"] == len(payload)
    assert payload in captured_upload["raw"]

    client.walk = lambda code, **kw: [  # type: ignore[method-assign]
        {
            "id": "streamFid",
            "name": "backup.zst",
            "size": len(payload),
            "md5": expected_md5,
            "link": "https://store1.gofile.io/download/web/streamFid/backup.zst",
            "canAccess": True,
        }
    ]
    sink = io.BytesIO()
    dl = client.stream_download("STRMCODE", sink)
    assert dl["ok"] is True and dl["verified"] is True
    assert sink.getvalue() == payload and dl["sha256"] == expected_sha
    client.close()


def test_parallel_queue_drain_isolates_jobs(tmp_path: Path) -> None:
    qdir = tmp_path / "pqueue"
    out_dir = tmp_path / "pout"
    out_dir.mkdir()
    dq = DownloadQueue(qdir)
    for idx in range(4):
        dq.add(f"CODE{idx}", str(out_dir), workers=2)

    class ConcurrentFakeClient:
        token = "owner-queue-tok"
        cancel_event = None

        def download(self, code: str, outdir: str, **kw: Any) -> list[dict[str, Any]]:
            return [{"file": f"{code}.bin", "ok": True}]

    summary = dq.drain(ConcurrentFakeClient(), jobs=4)
    assert summary["total"] == 4 and summary["completed"] == 4 and summary["failed"] == 0


def test_dedup_clone_skill_progress_callback_and_i18n(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import gofile_tool
    from gofile_tool import TokenPool, i18n
    from gofile_tool.cli.engine import run as engine_run
    from gofile_tool.cli.profiles import dispatch as frontend_dispatch
    from gofile_tool.cli.skill_cli import install_skill, validate_bundled_skill
    from gofile_tool.skill.scripts import cleanup_locks, preflight_check

    # 1. Lazy TokenPool export on top-level gofile_tool
    pool = TokenPool(["t1", "t2"])
    assert len(pool) == 2 and gofile_tool.TokenPool is TokenPool

    # 2. Progress callback via BandwidthLimiter / Gofile
    progress_events: list[tuple[int, int]] = []
    client = Gofile(
        token="owner-tok",
        auth_mode="api",
        progress_callback=lambda chunk, total: progress_events.append((chunk, total)),
    )
    client.limiter.consume(1024, 1e12)
    client.limiter.consume(2048, 1e12)
    assert progress_events == [(1024, 1024), (2048, 3072)]

    # 3. Remote deduplication (preview + apply) and server-side cloud clone
    deleted_batches: list[list[str]] = []

    def fake_info(code: str, **kw: Any) -> dict[str, Any]:
        if code == "SHARE99":
            return {"data": {"id": "resolvedUuid99", "type": "folder", "name": "shared-pack"}}
        return {
            "data": {
                "id": code,
                "type": "folder",
                "children": {
                    "f-old": {
                        "id": "f-old",
                        "name": "a.bin",
                        "type": "file",
                        "size": 100,
                        "md5": "deadbeef",
                        "createTime": 10,
                    },
                    "f-dup1": {
                        "id": "f-dup1",
                        "name": "copy_a.bin",
                        "type": "file",
                        "size": 100,
                        "md5": "DEADBEEF",
                        "createTime": 20,
                    },
                    "f-uniq": {
                        "id": "f-uniq",
                        "name": "b.bin",
                        "type": "file",
                        "size": 50,
                        "md5": "cafebabe",
                        "createTime": 30,
                    },
                },
            },
            "metadata": {"hasNextPage": False},
        }

    client.info = fake_info  # type: ignore[method-assign]
    client.delete = lambda ids: deleted_batches.append(list(ids)) or {"ok": True}  # type: ignore[method-assign]
    client.manage = lambda action, target, **kw: {  # type: ignore[method-assign]
        "status": "ok",
        "action": action,
        "target": target,
        "dest": kw.get("destination"),
    }

    preview = client.dedup("folderRoot1", recursive=True, apply=False)
    assert preview["duplicate_groups"] == 1
    assert preview["duplicate_files"] == 1
    assert preview["reclaimable_bytes"] == 100
    assert deleted_batches == []

    applied = client.dedup("folderRoot1", recursive=True, apply=True)
    assert applied["deleted_files"] == 1
    assert deleted_batches == [["f-dup1"]]

    cloned = client.clone("https://gofile.io/d/SHARE99", "destFolder88")
    assert cloned["ok"] is True and cloned["resolved_id"] == "resolvedUuid99"
    client.close()

    # 4. CLI safety gates on dedup --apply (requires --yes) and clone (requires --destination)
    monkeypatch.setenv("GOFILE_TOKEN", "t")
    env_dd, code_dd, _ = engine_run(["dedup", "folderRoot1", "--apply"])
    assert code_dd == 2 and "--yes" in env_dd["error"]["message"]
    env_cl, code_cl, _ = engine_run(["clone", "SHARE99"])
    assert code_cl == 2 and "--destination" in env_cl["error"]["message"]

    # 5. Bundled Agent Skill validation, CLI (`gft skill`), and helper scripts
    check_res = validate_bundled_skill()
    assert check_res["valid"] is True and len(check_res["verified_scripts"]) == 3
    dest_skills = tmp_path / "agent_skills"
    assert install_skill(dest_skills)["installed"] is True
    assert (dest_skills / "gofile-tool" / "SKILL.md").is_file()
    with pytest.raises(GofileError):
        install_skill(dest_skills, force=False)
    inst_force = install_skill(dest_skills, force=True)
    assert inst_force["installed"] is True
    assert frontend_dispatch(["skill", "check", "--json"]) == 0
    assert frontend_dispatch(["sk", "path", "--json"]) == 0
    assert preflight_check.main(["--out", str(tmp_path)]) == 0
    assert cleanup_locks.main([str(tmp_path)]) == 0

    # 6. Vietnamese localization for 0.2.3 messages
    i18n.set_language("vi")
    try:
        assert "1..1024" in i18n.translate("workers must be 1..1024")
        assert "--yes" in i18n.translate(
            "dedup --apply deletes duplicate remote files and requires --yes"
        )
    finally:
        i18n.set_language("en")
