"""Comprehensive boundary and rejection coverage for 0.2.3 core, auth, CLI, journal, and MCP modules."""

from __future__ import annotations

import asyncio
import hashlib
import os
import runpy
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import gofile_tool.api.dedup as dedup_mod
import gofile_tool.api.transport as transport_mod
import gofile_tool.authentication.provider as provider_mod
import gofile_tool.authentication.quickjs_provider as qjs_mod
import gofile_tool.authentication.token_pool as pool_mod
import gofile_tool.filesystem.store as store_mod
import gofile_tool.jobs.reconcile as reconcile_mod
from gofile_tool import Gofile, GofileError, TokenPool
from gofile_tool.api.dedup import clone_content, dedup_folder
from gofile_tool.authentication.provider import AutoTokenProvider, build_token_provider
from gofile_tool.authentication.quickjs_provider import QuickJSTokenProvider
from gofile_tool.authentication.token_pool import read_token_pool_file
from gofile_tool.cli import engine, skill_cli, supervisor
from gofile_tool.filesystem.store import _open_runtime_lock, _runtime_lock_dir_fd, clean_idle_locks
from gofile_tool.integrations.mcp.policy import _sqlite_summary
from gofile_tool.jobs.download_queue import DownloadQueue
from gofile_tool.jobs.download_queue import main as queue_run_cli
from gofile_tool.jobs.journal import SQLiteJournal, _read_sqlite_snapshot, open_journal
from gofile_tool.jobs.reconcile import reconcile_upload_job
from gofile_tool.skill.scripts import cleanup_locks, preflight_check, reconcile_inflight


def test_dedup_and_clone_edge_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    pages: dict[tuple[str, int], dict[str, Any]] = {
        ("root", 1): {
            "data": {
                "type": "folder",
                "children": {
                    f"c{i}": (
                        {"id": "sub", "type": "folder", "name": "sub"}
                        if i == 0
                        else {"id": "root", "type": "folder", "name": "cycle"}
                        if i == 1
                        else {"id": None, "type": "file", "name": "bad"}
                        if i == 2
                        else {"id": "nomd5", "type": "file", "name": "x.bin", "size": 1, "md5": ""}
                        if i == 3
                        else {"id": f"other{i}", "type": "note", "name": f"n{i}"}
                    )
                    for i in range(1000)
                },
            },
            "metadata": {"hasNextPage": True},
        },
        ("root", 2): {
            "data": {
                "type": "folder",
                "children": {
                    "dup": {"id": "sub", "type": "folder", "name": "sub"},
                    "extra": {
                        "id": "extra1",
                        "type": "file",
                        "name": "e.bin",
                        "size": 2,
                        "md5": "def",
                        "createTime": 2,
                    },
                },
            },
            "metadata": {"hasNextPage": False},
        },
        ("sub", 1): {
            "data": {
                "type": "folder",
                "children": [
                    {
                        "id": "f1",
                        "type": "file",
                        "name": "a.bin",
                        "size": 3,
                        "md5": "abc",
                        "createTime": 1,
                    }
                ],
            },
            "metadata": {"hasNextPage": False},
        },
    }

    class FakeClient:
        deadline = 30.0

        def require_owner(self) -> None:
            return None

        def info(self, code: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
            if code == "notfolder":
                return {"data": {"type": "file"}}
            if code == "missingid":
                return {"data": {"type": "folder", "id": "   "}}
            return pages[(code, page)]

    monkeypatch.setattr(dedup_mod, "MAX_DEDUP_PAGES", 2)
    res = dedup_folder(FakeClient(), "root", recursive=True, same_name=False, apply=False)
    assert res["scanned_files"] == 3
    assert res["duplicate_groups"] == 0

    with pytest.raises(GofileError) as exc:
        dedup_folder(FakeClient(), "notfolder")
    assert exc.value.code == "INVALID_INPUT"

    with pytest.raises(GofileError) as exc2:
        clone_content(FakeClient(), "missingid", "destfolder")
    assert exc2.value.code == "SCHEMA_ERROR"


def test_transport_session_lease_and_rate_limit_website_rotation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = TokenPool(["tokA", "tokB"])
    with Gofile(token_pool=pool, auth_mode="auto", retries=1) as client:
        lease = client.session()
        assert "User-Agent" in lease.headers
        assert lease.__exit__() is None

    # Proxy path + monkeypatched Session branch:
    class DummySession:
        def __init__(self) -> None:
            self.trust_env = True
            self.proxies: dict[str, str] = {}
            self.headers: dict[str, str] = {}
            self.calls = 0

        def __enter__(self) -> DummySession:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def request(self, *_: Any, **kwargs: Any) -> Any:
            class _Resp:
                def __init__(
                    self, status_code: int, headers: dict[str, str], payload: dict[str, Any]
                ) -> None:
                    self.status_code = status_code
                    self.headers = headers
                    self._payload = payload

                def __enter__(self) -> _Resp:
                    return self

                def __exit__(self, *_: object) -> None:
                    return None

                def json(self) -> dict[str, Any]:
                    return self._payload

            self.calls += 1
            hdrs = kwargs.get("headers") or {}
            if self.calls == 1:
                return _Resp(429, {"Retry-After": "0"}, {"status": "error-rateLimit"})
            assert hdrs["Authorization"] == "Bearer tokB"
            assert hdrs["X-Website-Token"] == "wt-tokB"
            return _Resp(200, {}, {"status": "ok", "data": {"ok": 1}})

    dummy = DummySession()
    monkeypatch.setattr(transport_mod.requests, "Session", lambda: dummy)
    c2 = Gofile(token_pool=TokenPool(["tokA", "tokB"]), proxy="http://127.0.0.1:8080", retries=1)
    monkeypatch.setattr(c2, "provider", SimpleNamespace(get=lambda tok, timeout=45: f"wt-{tok}"))
    monkeypatch.setattr(c2, "pause", lambda *a, **k: None)
    out = c2.request("GET", "/contents/abc", auth=True, website=True)
    assert out["status"] == "ok"

    # rotate_token when pool.rotate returns same token:
    c3 = Gofile(token_pool=TokenPool(["tokA", "tokB"]))
    c3.token = "other"

    class _SamePool:
        def __len__(self) -> int:
            return 2

        def rotate(self, prev: Any) -> Any:
            return prev

    c3.token_pool = _SamePool()  # type: ignore[assignment]
    assert c3.rotate_token() is False


def test_provider_auto_fallback_and_quickjs_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    qjs = build_token_provider("quickjs")
    assert isinstance(qjs, QuickJSTokenProvider)

    auto = AutoTokenProvider()
    monkeypatch.setattr(
        auto.quickjs,
        "get",
        lambda token, timeout=15: (_ for _ in ()).throw(
            GofileError("WEBSITE_TOKEN_UNAVAILABLE", "x")
        ),
    )
    auto.browser.script_sha256 = "a" * 64
    monkeypatch.setattr(auto.browser, "get", lambda token, timeout=45: "browser-wt")
    assert auto.get("tok123") == "browser-wt"
    assert auto.backend == "browser"
    assert auto.script_sha256 == "a" * 64
    auto.invalidate()


def test_quickjs_provider_all_error_and_redaction_branches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeResp:
        def __init__(self, status_code: int, chunks: list[bytes]) -> None:
            self.status_code = status_code
            self._chunks = chunks

        def __enter__(self) -> FakeResp:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def iter_content(self, _sz: int) -> Any:
            return iter(self._chunks)

    class FakeSess:
        def __init__(self, resp: FakeResp) -> None:
            self._resp = resp
            self.trust_env = True
            self.proxies: dict[str, str] = {}
            self.headers: dict[str, str] = {}

        def __enter__(self) -> FakeSess:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def get(self, *_: Any, **__: Any) -> FakeResp:
            return self._resp

    # 1. Non-200 status:
    p = QuickJSTokenProvider(proxy="http://user%40a:pa%3Ass@127.0.0.1:8080")
    monkeypatch.setattr(qjs_mod.requests, "Session", lambda: FakeSess(FakeResp(503, [])))
    with pytest.raises(GofileError):
        p.get("tok")

    # 2. Oversized >8 MiB script:
    monkeypatch.setattr(
        qjs_mod.requests,
        "Session",
        lambda: FakeSess(FakeResp(200, [b"", b"x" * (qjs_mod.MAX_SCRIPT_BYTES + 1)])),
    )
    with pytest.raises(GofileError):
        p.get("tok")

    # 3. Invalid empty generateWT return:
    bad_js = b"function generateWT(t) { return ''; }"
    monkeypatch.setattr(qjs_mod.requests, "Session", lambda: FakeSess(FakeResp(200, [b"", bad_js])))
    with pytest.raises(GofileError):
        p.get("tok")

    # 4. Proxy credential redaction + secret matching digest sets script_sha256 = None:
    ok_js = b"function generateWT(t) { return 'wt-' + t; }"
    digest = hashlib.sha256(ok_js).hexdigest()
    monkeypatch.setattr(qjs_mod.requests, "Session", lambda: FakeSess(FakeResp(200, [ok_js])))
    wt = p.get(digest[:16])
    assert wt.startswith("wt-")
    assert p.script_sha256 is None

    # 5. Malformed proxy URL triggers ValueError in urlsplit -> script_sha256 = None:
    p_bad_proxy = QuickJSTokenProvider(proxy="http://[::1:8080")
    monkeypatch.setattr(provider_mod, "UA", "ua")
    monkeypatch.setattr(p_bad_proxy, "_fetch_script", lambda timeout: ok_js)
    assert p_bad_proxy.get("normal-token") == "wt-normal-token"
    assert p_bad_proxy.script_sha256 is None


def test_token_pool_all_validation_and_rotation_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(GofileError):
        TokenPool(["   "])
    with pytest.raises(GofileError):
        TokenPool(["bad\ntoken"])

    single = TokenPool(["onlyone"])
    assert list(single.tokens) == ["onlyone"]
    assert single.rotate("onlyone") == "onlyone"

    pair = TokenPool(["t1", "t2"])
    assert pair.rotate("already-rotated") == "t1"
    assert pair.rotate(None) == "t2"

    # Missing file:
    with pytest.raises(GofileError):
        read_token_pool_file(tmp_path / "missing.tokens")

    # Symlink file:
    real = tmp_path / "real.tokens"
    real.write_text("tok1\n", encoding="utf-8")
    os.chmod(real, 0o600)
    sym = tmp_path / "sym.tokens"
    sym.symlink_to(real)
    with pytest.raises(GofileError):
        read_token_pool_file(sym)

    # Directory instead of regular file:
    dpath = tmp_path / "dir.tokens"
    dpath.mkdir()
    with pytest.raises(GofileError):
        read_token_pool_file(dpath)

    # Exceeds MAX_POOL_BYTES:
    big = tmp_path / "big.tokens"
    big.write_bytes(b"a" * 32)
    os.chmod(big, 0o600)
    monkeypatch.setattr(pool_mod, "MAX_POOL_BYTES", 10)
    with pytest.raises(GofileError):
        read_token_pool_file(big)
    monkeypatch.undo()

    # Invalid UTF-8:
    bad_utf8 = tmp_path / "utf8.tokens"
    bad_utf8.write_bytes(b"\xff\xfe")
    os.chmod(bad_utf8, 0o600)
    with pytest.raises(GofileError):
        read_token_pool_file(bad_utf8)

    # Empty / comments only:
    empty = tmp_path / "empty.tokens"
    empty.write_text("# comment\n   \n", encoding="utf-8")
    os.chmod(empty, 0o600)
    with pytest.raises(GofileError):
        read_token_pool_file(empty)

    # Exceeds MAX_POOL_TOKENS:
    many = tmp_path / "many.tokens"
    many.write_text("t1\nt2\nt3\n", encoding="utf-8")
    os.chmod(many, 0o600)
    monkeypatch.setattr(pool_mod, "MAX_POOL_TOKENS", 2)
    with pytest.raises(GofileError):
        read_token_pool_file(many)


def test_client_convenience_methods(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    c = Gofile(token="tok", auth_mode="api")
    monkeypatch.setattr(c, "manage", lambda op, *a, **k: {"op": op})
    assert c.account() == {"op": "account"}
    assert c.servers() == {"op": "servers"}
    monkeypatch.setattr("gofile_tool.client.compute_quota", lambda client: {"account_id": "acc1"})
    assert c.quota() == {"account_id": "acc1"}
    monkeypatch.setattr(
        "gofile_tool.client.reconcile_upload_job",
        lambda client, jd, apply=False: {"reconciled": True, "applied": apply},
    )
    assert c.reconcile_job(tmp_path, apply=True) == {"reconciled": True, "applied": True}


def test_cli_commands_engine_supervisor_and_skill_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pool_file = tmp_path / "pool.tokens"
    pool_file.write_text("tok1\ntok2\n", encoding="utf-8")
    os.chmod(pool_file, 0o600)
    tok_file = tmp_path / "one.token"
    tok_file.write_text("tok1\n", encoding="utf-8")
    os.chmod(tok_file, 0o600)

    # Both --token-file and --token-pool rejected:
    rc = engine.main(
        ["info", "abc", "--token-file", str(tok_file), "--token-pool", str(pool_file), "--json"]
    )
    assert rc == 2

    # Invalid segments / upload-workers / chunk-size:
    assert engine.main(["download", "abc", "--segments", "0", "--json"]) == 2
    assert engine.main(["upload", "abc", "--upload-workers", "0", "--json"]) == 2
    assert engine.main(["pack-upload", "abc", "--chunk-size", "1024", "--json"]) == 2
    capsys.readouterr()

    # _execute_download with segments=2 & _execute_upload with upload_workers/reconcile/sqlite:
    class StubClient:
        token = "tok1"
        warnings: list[str] = []

        def __init__(self, **_: Any) -> None:
            pass

        def download(self, *_: Any, **kw: Any) -> list[dict[str, Any]]:
            assert kw["segments"] == 2
            return [{"file": "a", "ok": True, "size": 1}]

        def upload_tree(self, *_: Any, **kw: Any) -> dict[str, Any]:
            assert kw["workers"] == 4
            assert kw["reconcile"] is True
            assert kw["journal_backend"] == "sqlite"
            return {"files": [], "completed": 0, "failed": 0}

    monkeypatch.setattr(engine, "Gofile", StubClient)
    assert (
        engine.main(
            [
                "download",
                "abc",
                "-o",
                str(tmp_path),
                "--segments",
                "2",
                "--token-pool",
                str(pool_file),
                "--json",
            ]
        )
        == 0
    )
    src_dir = tmp_path / "up_src"
    src_dir.mkdir()
    assert (
        engine.main(
            [
                "upload",
                str(src_dir),
                "--recursive",
                "--folder-id",
                "dest1",
                "--job-dir",
                str(tmp_path / "job"),
                "--upload-workers",
                "4",
                "--reconcile",
                "--journal-backend",
                "sqlite",
                "--token-file",
                str(tok_file),
                "--json",
            ]
        )
        == 0
    )
    capsys.readouterr()

    # stream-download to '-' success & failure in engine.main:
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_download",
        lambda *a, **k: {"ok": True, "size": 0},
    )
    assert engine.main(["stream-download", "abc", "-o", "-"]) == 0
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_download",
        lambda *a, **k: (_ for _ in ()).throw(GofileError("NOT_FOUND", "missing")),
    )
    assert engine.main(["stream-download", "abc", "-o", "-"]) == 3
    err_out = capsys.readouterr().err
    assert '"NOT_FOUND"' in err_out

    # supervisor: --token-stdin conflict with stream-upload, plus stream-download pass-through:
    monkeypatch.setattr(
        sys, "argv", ["gft", "stream-upload", "--name", "a.bin", "--token-stdin", "--json"]
    )
    with pytest.raises(SystemExit) as se1:
        supervisor.entrypoint()
    assert se1.value.code == 2

    monkeypatch.setattr(engine, "main", lambda argv: 0)
    monkeypatch.setattr(sys, "argv", ["gft", "stream-download", "abc", "-o", "-"])
    with pytest.raises(SystemExit) as se2:
        supervisor.entrypoint()
    assert se2.value.code == 0
    capsys.readouterr()

    # skill_cli edge cases:
    assert skill_cli.skill_main(["show", "--json"]) == 0
    out_skills = tmp_path / "installed_skills"
    assert skill_cli.skill_main(["install", "-o", str(out_skills), "--json"]) == 0
    assert skill_cli.skill_main(["install", "-o", str(out_skills), "--json"]) == 2
    capsys.readouterr()

    file_not_dir = tmp_path / "not_a_dir"
    file_not_dir.write_text("x", encoding="utf-8")
    with pytest.raises(GofileError) as sk_err1:
        skill_cli.install_skill(file_not_dir)
    assert sk_err1.value.code == "UNSAFE_PATH"

    sym_parent = tmp_path / "sym_skills"
    sym_parent.mkdir()
    (sym_parent / "gofile-tool").symlink_to(out_skills)
    with pytest.raises(GofileError) as sk_err2:
        skill_cli.install_skill(sym_parent, force=True)
    assert sk_err2.value.code == "UNSAFE_PATH"

    fake_skill_root = tmp_path / "broken_skill"
    fake_skill_root.mkdir()
    monkeypatch.setattr(skill_cli, "_skill_root", lambda: fake_skill_root)
    with pytest.raises(GofileError):
        skill_cli.validate_bundled_skill()
    for rel in skill_cli._SKILL_FILES:
        p = fake_skill_root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# ok\n", encoding="utf-8")
    with pytest.raises(GofileError):
        skill_cli.validate_bundled_skill()


def test_skill_helper_scripts_and_dunder_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tok_file = tmp_path / "owner.token"
    tok_file.write_text("tok123\n", encoding="utf-8")
    os.chmod(tok_file, 0o600)

    class _FakeGofileCtx:
        def __init__(self, **_: Any) -> None:
            pass

        def __enter__(self) -> _FakeGofileCtx:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def quota(self) -> dict[str, str]:
            return {"account_id": "a1"}

    # cleanup_locks error + __main__:
    monkeypatch.setattr(
        cleanup_locks,
        "clean_idle_locks",
        lambda target: (_ for _ in ()).throw(GofileError("FILESYSTEM_ERROR", "boom")),
    )
    assert cleanup_locks.main([]) == 6
    monkeypatch.undo()
    monkeypatch.setattr(sys, "argv", ["cleanup_locks.py", str(tmp_path)])
    with pytest.raises(SystemExit) as se1:
        runpy.run_path(cleanup_locks.__file__, run_name="__main__")
    assert se1.value.code == 0

    # preflight_check with --token-file + error + __main__:
    monkeypatch.setattr(preflight_check, "Gofile", _FakeGofileCtx)
    assert preflight_check.main(["--out", str(tmp_path), "--token-file", str(tok_file)]) == 0
    assert (
        preflight_check.main(["--out", str(tmp_path), "--token-file", str(tmp_path / "nope")]) == 6
    )
    monkeypatch.setattr(sys, "argv", ["preflight_check.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as se2:
        runpy.run_path(preflight_check.__file__, run_name="__main__")
    assert se2.value.code == 0

    # reconcile_inflight success + error + __main__:
    monkeypatch.setattr(reconcile_inflight, "Gofile", _FakeGofileCtx)
    monkeypatch.setattr(
        reconcile_inflight,
        "reconcile_upload_job",
        lambda client, jd, apply=False: {"reconciled": True, "applied": apply},
    )
    assert (
        reconcile_inflight.main(
            ["--job-dir", str(tmp_path), "--token-file", str(tok_file), "--apply"]
        )
        == 0
    )
    assert (
        reconcile_inflight.main(
            ["--job-dir", str(tmp_path), "--token-file", str(tmp_path / "missing")]
        )
        == 6
    )
    monkeypatch.setattr("gofile_tool.Gofile", _FakeGofileCtx)
    monkeypatch.setattr(
        "gofile_tool.jobs.reconcile.reconcile_upload_job",
        lambda client, jd, apply=False: {"reconciled": True, "applied": apply},
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["reconcile_inflight.py", "--job-dir", str(tmp_path), "--token-file", str(tok_file)],
    )
    with pytest.raises(SystemExit) as se3:
        runpy.run_path(reconcile_inflight.__file__, run_name="__main__")
    assert se3.value.code == 0


def test_store_locks_queue_journal_reconcile_and_mcp_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # filesystem/store.py branches:
    monkeypatch.setattr(store_mod, "ANCHORED", False)
    assert _runtime_lock_dir_fd() is None
    assert _open_runtime_lock(os.stat(tmp_path), "leaf") is None
    assert clean_idle_locks(None)["removed"] == 0
    assert clean_idle_locks(tmp_path / "nonexistent")["removed"] == 0
    monkeypatch.undo()

    # Bad permissions on runtime lock dir & OSError:
    bad_tmp = tmp_path / "badtmp"
    bad_tmp.mkdir()
    uid = os.getuid()
    bad_lock_dir = bad_tmp / f"gft-locks-{uid}"
    bad_lock_dir.mkdir(mode=0o777)
    os.chmod(bad_lock_dir, 0o777)
    monkeypatch.setattr(store_mod.tempfile, "gettempdir", lambda: str(bad_tmp))
    assert _runtime_lock_dir_fd() is None
    os.chmod(bad_lock_dir, 0o700)
    # Place a directory & symlink & busy lock inside runtime lock dir:
    (bad_lock_dir / "subdir.lock").mkdir()
    real_f = tmp_path / "real.txt"
    real_f.write_text("x", encoding="utf-8")
    (bad_lock_dir / "sym.lock").symlink_to(real_f)
    busy_lock = bad_lock_dir / "busy.lock"
    busy_lock.write_text("", encoding="utf-8")
    monkeypatch.setattr(
        store_mod,
        "lock_file",
        lambda fd: (_ for _ in ()).throw(GofileError("BUSY", "held")),
    )
    summary = clean_idle_locks(tmp_path)
    assert summary["busy"] == 1
    monkeypatch.undo()

    # _runtime_lock_dir_fd OSError & _open_runtime_lock OSError / hardlinked lockfile:
    monkeypatch.setattr(
        store_mod.os, "open", lambda *a, **k: (_ for _ in ()).throw(OSError("denied"))
    )
    assert _runtime_lock_dir_fd() is None
    monkeypatch.undo()

    monkeypatch.setattr(store_mod.tempfile, "gettempdir", lambda: str(bad_tmp))
    orig_open = os.open

    def fail_leaf_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: Any = None) -> int:
        if dir_fd is not None:
            raise OSError("leaf fail")
        return orig_open(path, flags, mode)

    monkeypatch.setattr(store_mod.os, "open", fail_leaf_open)
    assert _open_runtime_lock(os.stat(tmp_path), "x.bin") is None
    monkeypatch.undo()

    monkeypatch.setattr(store_mod.tempfile, "gettempdir", lambda: str(bad_tmp))
    monkeypatch.setattr(
        store_mod.os,
        "fstat",
        lambda fd: SimpleNamespace(
            st_mode=os.stat(bad_lock_dir).st_mode if fd == 0 else 0o100600,
            st_uid=uid,
            st_nlink=2,
        ),
    )
    # Hardlink check on leaf lock returns None:
    monkeypatch.undo()
    monkeypatch.setattr(store_mod.tempfile, "gettempdir", lambda: str(bad_tmp))
    real_fstat = os.fstat
    calls = {"n": 0}

    def fake_fstat(fd: int) -> Any:
        calls["n"] += 1
        st = real_fstat(fd)
        if calls["n"] == 2:
            return SimpleNamespace(st_mode=st.st_mode, st_uid=st.st_uid, st_nlink=2)
        return st

    monkeypatch.setattr(store_mod.os, "fstat", fake_fstat)
    assert _open_runtime_lock(os.stat(tmp_path), "hardlinked.bin") is None
    monkeypatch.undo()

    # clean_idle_locks os.open OSError:
    leg_dir = tmp_path / "leg"
    leg_dir.mkdir()
    (leg_dir / ".gft-lock-1").write_text("", encoding="utf-8")
    monkeypatch.setattr(store_mod, "ANCHORED", False)
    monkeypatch.setattr(
        store_mod.os, "open", lambda *a, **k: (_ for _ in ()).throw(OSError("cannot open"))
    )
    assert clean_idle_locks(leg_dir)["removed"] == 0
    monkeypatch.undo()

    # download_queue.py: invalid jobs + CLI drain partial failure:
    q = DownloadQueue(tmp_path / "qroot")
    with pytest.raises(GofileError):
        q.drain(SimpleNamespace(), jobs=0)
    out_dl = tmp_path / "qout"
    out_dl.mkdir(mode=0o700)
    q.add("badcode", out_dl)
    monkeypatch.setattr(
        "gofile_tool.Gofile",
        lambda **kw: SimpleNamespace(
            token="tok",
            cancel_event=None,
            download=lambda *a, **k: [
                {"file": "f", "ok": False, "error": {"code": "NETWORK_ERROR"}}
            ],
        ),
    )
    assert queue_run_cli(["--queue-dir", str(tmp_path / "qroot"), "drain"]) == 5

    # journal.py branches:
    with pytest.raises(GofileError):
        open_journal(tmp_path / "j1", backend="bogus")
    sj = SQLiteJournal(tmp_path / "j_closed")
    with pytest.raises(GofileError):
        sj._db()
    # __exit__ when conn is None:
    sj.store.__enter__()
    sj.__exit__(None, None, None)

    with SQLiteJournal(tmp_path / "j_pending") as jpen:
        jpen.write(
            {
                "version": 1,
                "binding": "b",
                "directories": {"": "root"},
                "files": {"a.txt": {"sha256": "s", "md5": "m", "size": 1, "state": "pending"}},
                "inflight": None,
            }
        )
    snap = _read_sqlite_snapshot(tmp_path / "j_pending" / "state.sqlite3")
    assert "id" not in snap["files"]["a.txt"]

    # Bad version in sqlite snapshot:
    bad_ver_db = tmp_path / "bad_ver.sqlite3"
    conn = sqlite3.connect(bad_ver_db)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT INTO meta VALUES ('version', '99')")
    conn.commit()
    conn.close()
    with pytest.raises(GofileError):
        _read_sqlite_snapshot(bad_ver_db)

    # Corrupt sqlite file:
    corrupt_db = tmp_path / "corrupt.sqlite3"
    corrupt_db.write_bytes(b"not a sqlite file at all")
    with pytest.raises(GofileError):
        _read_sqlite_snapshot(corrupt_db)

    # reconcile.py branches:
    class RecClient:
        deadline = 30.0

        def __init__(self, children: list[dict[str, Any]]) -> None:
            self._children = children

        def require_owner(self) -> None:
            return None

        def info(self, code: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
            return {
                "data": {"type": "folder", "children": list(self._children)},
                "metadata": {"hasNextPage": True},
            }

    rc = RecClient([])
    with pytest.raises(GofileError):
        reconcile_upload_job(rc, None)
    with pytest.raises(GofileError):
        reconcile_upload_job(rc, tmp_path / "no_such_dir")
    empty_j = tmp_path / "empty_j"
    empty_j.mkdir()
    with pytest.raises(GofileError):
        reconcile_upload_job(rc, empty_j)

    # No inflight:
    j_no_inf = tmp_path / "j_no_inf"
    with open_journal(j_no_inf, backend="json") as j:
        j.write(
            {"version": 1, "binding": "b", "directories": {"": "r"}, "files": {}, "inflight": None}
        )
    assert reconcile_upload_job(rc, j_no_inf)["reason"] == "No inflight mutations present"

    # Malformed entry / path / missing parent / missing file record / unknown kind:
    for bad_inf in (
        ["not-dict"],
        [{"kind": "upload", "path": ""}],
        [{"kind": "upload", "path": "unmapped/a.bin"}],
        [{"kind": "upload", "path": "ghost.bin"}],
        [{"kind": "bogus", "path": "a.bin"}],
    ):
        j_bad = tmp_path / f"j_bad_{abs(hash(str(bad_inf)))}"
        with open_journal(j_bad, backend="json") as j:
            j.write(
                {
                    "version": 1,
                    "binding": "b",
                    "directories": {"": "rootid"},
                    "files": {
                        "a.bin": {"size": 1, "md5": "aa", "sha256": "bb", "state": "pending"}
                    },
                    "inflight": bad_inf,
                }
            )
        with pytest.raises(GofileError):
            reconcile_upload_job(rc, j_bad)

    # Upload 0 matches (absent_reset_pending) + mkdir 1 match + mkdir 0 matches on JSON journal:
    j_mix = tmp_path / "j_mix"
    with open_journal(j_mix, backend="json") as j:
        j.write(
            {
                "version": 1,
                "binding": "b",
                "directories": {"": "rootid"},
                "files": {"a.bin": {"size": 1, "md5": "aa", "sha256": "bb", "state": "pending"}},
                "inflight": [
                    {"kind": "upload", "path": "a.bin"},
                    {"kind": "mkdir", "path": "sub1"},
                    {"kind": "mkdir", "path": "sub_absent"},
                ],
            }
        )
    monkeypatch.setattr(reconcile_mod, "MAX_RECONCILE_PAGES", 1)
    rc_mkdir = RecClient(
        [
            {"id": "sub1id", "type": "folder", "name": "sub1"},
            {"id": "sub1id", "type": "folder", "name": "sub1"},  # duplicate seen id skipped
        ]
    )
    dry = reconcile_upload_job(rc_mkdir, j_mix, apply=False)
    assert "backup" not in dry
    applied = reconcile_upload_job(rc_mkdir, j_mix, apply=True)
    assert applied["backup"].endswith(".bak." + applied["backup"].rsplit(".", 1)[-1])

    # Ambiguous >1 file matches & >1 folder matches:
    for inf_entry, kids in (
        (
            [{"kind": "upload", "path": "a.bin"}],
            [
                {"id": "f1", "type": "file", "name": "a.bin", "size": 1, "md5": "aa"},
                {"id": "f2", "type": "file", "name": "a.bin", "size": 1, "md5": "aa"},
            ],
        ),
        (
            [{"kind": "mkdir", "path": "dupdir"}],
            [
                {"id": "d1", "type": "folder", "name": "dupdir"},
                {"id": "d2", "type": "folder", "name": "dupdir"},
            ],
        ),
    ):
        j_amb = tmp_path / f"j_amb_{inf_entry[0]['kind']}"
        with open_journal(j_amb, backend="json") as j:
            j.write(
                {
                    "version": 1,
                    "binding": "b",
                    "directories": {"": "rootid"},
                    "files": {
                        "a.bin": {"size": 1, "md5": "aa", "sha256": "bb", "state": "pending"}
                    },
                    "inflight": inf_entry,
                }
            )
        with pytest.raises(GofileError) as amb_err:
            reconcile_upload_job(RecClient(kids), j_amb)
        assert amb_err.value.code == "PARTIAL_FAILURE"

    # MCP execution, policy, and server edge branches:
    pytest.importorskip("mcp")
    from gofile_tool.integrations.mcp.execution import OperationRunner
    from gofile_tool.integrations.mcp.server import create_server

    with pytest.raises(GofileError):
        OperationRunner(0)

    sym_db = tmp_path / "sym_state.sqlite3"
    sym_db.symlink_to(bad_ver_db)
    with pytest.raises(GofileError):
        _sqlite_summary(sym_db)
    with pytest.raises(GofileError):
        _sqlite_summary(bad_ver_db)
    with pytest.raises(GofileError):
        _sqlite_summary(corrupt_db)

    bad_state_db = tmp_path / "bad_state.sqlite3"
    conn = sqlite3.connect(bad_state_db)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("CREATE TABLE files (path TEXT PRIMARY KEY, state TEXT)")
    conn.execute("INSERT INTO meta VALUES ('version', '1')")
    conn.execute("INSERT INTO files VALUES ('a', 'weird')")
    conn.commit()
    conn.close()
    with pytest.raises(GofileError):
        _sqlite_summary(bad_state_db)

    # create_server validation branches + tool execution branches:
    with pytest.raises(GofileError):
        create_server(tmp_path, allow_network=False, allow_tree=True, token="tok")
    with pytest.raises(GofileError):
        create_server(tmp_path, allow_network=True, allow_upload=True, token="tok")
    with pytest.raises(GofileError):
        create_server(tmp_path, max_plan_files=0)

    dl_dir = tmp_path / "mcp_dl"
    dl_dir.mkdir(mode=0o700)
    small_f = tmp_path / "small.bin"
    small_f.write_bytes(b"12345")

    class MCPClient:
        deadline = 30.0

        def require_owner(self) -> None:
            return None

        def info(self, *_: Any, **__: Any) -> dict[str, Any]:
            return {"data": {"type": "folder", "children": {}}, "metadata": {"hasNextPage": False}}

        def download(self, *_: Any, **kw: Any) -> list[dict[str, Any]]:
            assert kw["segments"] == 4
            return [{"file": "x", "ok": True}]

        def upload(self, *_: Any, **__: Any) -> dict[str, Any]:
            return {"file_id": "fid", "size": 5, "sha256": "s"}

    srv = create_server(
        tmp_path,
        download_root=dl_dir,
        allow_network=True,
        allow_account=True,
        allow_tree=True,
        allow_upload=True,
        upload_folder_id="folder123",
        token="tok",
        max_file_bytes=3,
        download_segments=4,
        client_factory=lambda **kw: MCPClient(),
    )

    async def _exercise_mcp() -> None:
        r1 = await srv.call_tool("gofile_job_status", {"directory": "a", "job_dir": "b"})
        assert r1.is_error is True
        r2 = await srv.call_tool("gofile_dedup", {"folder_id": "folder123"})
        assert r2.is_error is False
        r3 = await srv.call_tool("gofile_download", {"content": "code123", "directory": "."})
        assert r3.is_error is False
        r4 = await srv.call_tool("gofile_upload", {"source": "no_such_file.bin"})
        assert r4.is_error is True
        r5 = await srv.call_tool("gofile_upload", {"source": "small.bin"})
        assert r5.is_error is True

    asyncio.run(_exercise_mcp())


def test_final_100_percent_branch_closures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import hashlib
    import io
    import time

    import gofile_tool.transfers.download_worker as dw_mod
    import gofile_tool.transfers.pack as pack_mod
    import gofile_tool.transfers.sync as sync_mod
    from gofile_tool.transfers.archive import (
        archive_download,
        archive_upload,
        build_deterministic_targz,
    )
    from gofile_tool.transfers.pack import _resolve_upload_url, pack_upload
    from gofile_tool.transfers.stream_io import stream_upload
    from gofile_tool.transfers.sync import sync_pull, sync_push

    # 1. TokenPool.__iter__:
    tp = TokenPool(["t1", "t2"])
    assert list(tp) == ["t1", "t2"]

    # 2. QuickJS proxy with username and NO password (`part` None branch):
    p_nopa = QuickJSTokenProvider(proxy="http://useronly@127.0.0.1:8080")
    monkeypatch.setattr(
        p_nopa, "_fetch_script", lambda timeout: b"function generateWT(t) { return 'wt-' + t; }"
    )
    assert p_nopa.get("tokx") == "wt-tokx"

    # 3. clean_idle_locks when ANCHORED=True and runtime_dir does not exist:
    monkeypatch.setattr(store_mod.tempfile, "gettempdir", lambda: str(tmp_path / "nonexistent_tmp"))
    assert clean_idle_locks(None)["removed"] == 0
    monkeypatch.undo()

    # 4. download_queue CLI drain with 0 failures (389->399):
    q_ok_root = tmp_path / "q_ok_root"
    q_ok = DownloadQueue(q_ok_root)
    q_ok_out = tmp_path / "q_ok_out"
    q_ok_out.mkdir(mode=0o700)
    q_ok.add("okcode", q_ok_out)
    monkeypatch.setattr(
        "gofile_tool.Gofile",
        lambda **kw: SimpleNamespace(
            token="tok",
            cancel_event=None,
            download=lambda *a, **k: [{"file": "f", "ok": True, "size": 1}],
        ),
    )
    assert queue_run_cli(["--queue-dir", str(q_ok_root), "drain"]) == 0
    monkeypatch.undo()

    # 5. reconcile.py: page += 1 (1000 children + MAX_RECONCILE_PAGES=2), confirmed_done dry-run (132->89),
    # and apply=True when neither json_file nor sqlite_file exists on disk (194->198):
    monkeypatch.setattr(reconcile_mod, "MAX_RECONCILE_PAGES", 2)

    class PagedRecClient:
        deadline = 30.0

        def require_owner(self) -> None:
            return None

        def info(self, code: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
            if page == 1:
                kids = [
                    {"id": f"k{i}", "type": "file", "name": f"o{i}.bin", "size": 1, "md5": "00"}
                    for i in range(999)
                ] + [{"id": "match1", "type": "file", "name": "a.bin", "size": 1, "md5": "aa"}]
                return {
                    "data": {"type": "folder", "children": kids},
                    "metadata": {"hasNextPage": True},
                }
            return {"data": {"type": "folder", "children": []}, "metadata": {"hasNextPage": False}}

    mem_state: dict[str, Any] = {
        "version": 1,
        "binding": "b",
        "directories": {"": "rootid"},
        "files": {"a.bin": {"size": 1, "md5": "aa", "sha256": "bb", "state": "pending"}},
        "inflight": [{"kind": "upload", "path": "a.bin"}],
    }

    class MemJournal:
        def __enter__(self) -> MemJournal:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> dict[str, Any]:
            return mem_state

        def write(self, st: dict[str, Any]) -> None:
            mem_state.update(st)

    empty_dir_j = tmp_path / "mem_j"
    empty_dir_j.mkdir()
    monkeypatch.setattr(reconcile_mod, "open_journal", lambda root: MemJournal())
    dry_rec = reconcile_upload_job(PagedRecClient(), empty_dir_j, apply=False)
    assert dry_rec["actions"][0]["resolution"] == "confirmed_done"
    app_rec = reconcile_upload_job(PagedRecClient(), empty_dir_j, apply=True)
    assert "backup" not in app_rec
    monkeypatch.undo()

    # 6. archive.py: passphrase=None + chunk_size pack mode (178->185) and plain .tar.gz archive_download (261->272):
    arc_src = tmp_path / "arc_src"
    arc_src.mkdir()
    (arc_src / "x.txt").write_bytes(b"plain")
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.pack_upload",
        lambda *a, **k: {"ok": True, "pack_folder_id": "pf"},
    )
    res_au_plain = archive_upload(
        SimpleNamespace(), arc_src, passphrase=None, chunk_size=1024 * 1024
    )
    assert res_au_plain["encrypted"] is False and res_au_plain["mode"] == "pack"
    monkeypatch.undo()

    plain_tar_file = tmp_path / "plain_bundle.tar.gz"
    build_deterministic_targz(arc_src, plain_tar_file)
    plain_tar_bytes = plain_tar_file.read_bytes()
    res_ad_plain = archive_download(
        SimpleNamespace(
            download=lambda _c, st, **kw: (
                (st / "plain_bundle.tar.gz").write_bytes(plain_tar_bytes) and [{"ok": True}]
            )
        ),
        "c",
        tmp_path / "ad_plain_out",
    )
    assert res_ad_plain["decrypted"] is False

    # 7. download_worker.py: segments=2 where _transfer_segmented returns False -> single-stream fallback (380->396):
    payload_dw = b"0123456789"
    md5_dw = hashlib.md5(payload_dw, usedforsecurity=False).hexdigest()
    c_dw = Gofile(token="tok", auth_mode="api")
    monkeypatch.setattr(dw_mod, "trusted_download_url", lambda u: u)
    monkeypatch.setattr(dw_mod, "_transfer_segmented", lambda *a, **k: False)

    class SingleResp:
        status_code = 200
        headers: dict[str, str] = {}

        def __enter__(self) -> SingleResp:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def iter_content(self, _sz: int) -> Any:
            return iter([payload_dw])

    monkeypatch.setattr(dw_mod, "_follow_redirects", lambda *a, **k: SingleResp())
    r_fb = dw_mod.transfer_one(
        c_dw,
        {
            "id": "dw1",
            "name": "fb.bin",
            "size": len(payload_dw),
            "md5": md5_dw,
            "link": "https://store1.gofile.io/d/1",
        },
        tmp_path,
        True,
        segments=2,
    )
    assert r_fb["ok"] is True
    monkeypatch.undo()

    # 8. pack.py: cached fastest URL (93->98), explicit folder_id (220->224), truncated rfh in fallback (270),
    # and 2 concurrent failing workers (290->exit):
    cached_c = SimpleNamespace(
        upload_region="fastest", _resolved_upload_url="https://upload-ap-sgp.gofile.io/uploadfile"
    )
    assert (
        _resolve_upload_url(cached_c, time.monotonic() + 10)
        == "https://upload-ap-sgp.gofile.io/uploadfile"
    )

    monkeypatch.setattr(pack_mod, "MIN_CHUNK_BYTES", 2)
    p_src = tmp_path / "p_src.bin"
    p_src.write_bytes(b"abcd")

    class TwoFailPackClient:
        token = "tok"
        deadline = 30.0

        def manage(self, op: str, *_: Any, **__: Any) -> dict[str, Any]:
            return {"data": {"id": "packfld"}}

        def upload(self, path: Path, **_: Any) -> dict[str, Any]:
            time.sleep(0.02)
            raise GofileError("NETWORK_ERROR", "both fail")

    with pytest.raises(GofileError):
        pack_upload(TwoFailPackClient(), p_src, folder_id="parentfld", chunk_size=2, workers=2)

    # Truncated source during fallback temp-part copy (line 270):
    orig_open_source = pack_mod.open_source
    open_calls = {"n": 0}

    class EmptyAfterFirstOpen:
        def __init__(self, fh: Any) -> None:
            self._fh = fh

        def __enter__(self) -> Any:
            open_calls["n"] += 1
            if open_calls["n"] == 1:
                return self._fh.__enter__()
            self._fh.__enter__()
            return io.BytesIO(b"")

        def __exit__(self, *a: object) -> None:
            self._fh.__exit__(*a)

    monkeypatch.setattr(
        pack_mod, "open_source", lambda path: EmptyAfterFirstOpen(orig_open_source(path))
    )
    with pytest.raises(GofileError) as tr_err:
        pack_upload(TwoFailPackClient(), p_src, folder_id="parentfld", chunk_size=4, workers=1)
    assert tr_err.value.code == "INTEGRITY_ERROR"
    monkeypatch.undo()

    # 9. stream_io.py: cached fastest URL (103->108) and public=True with page=None, code=None (169->171):
    class SuNoLinkSess:
        def __enter__(self) -> SuNoLinkSess:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def post(self, url: str, data: Any, **_: Any) -> Any:
            for _ in data:
                pass
            return SimpleNamespace(
                __enter__=lambda s: s,
                __exit__=lambda s, *a: None,
                status_code=200,
                headers={},
                json=lambda: {"status": "ok", "data": {"id": "f1", "size": 3}},
            )

    class SuNoLinkResp:
        status_code = 200
        headers: dict[str, str] = {}

        def __enter__(self) -> SuNoLinkResp:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"status": "ok", "data": {"id": "f1", "size": 3}}

    class SuNoLinkSess2:
        def __enter__(self) -> SuNoLinkSess2:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def post(self, url: str, data: Any, **_: Any) -> SuNoLinkResp:
            for _ in data:
                pass
            return SuNoLinkResp()

    su_cached = SimpleNamespace(
        token="tok",
        deadline=30.0,
        upload_region="fastest",
        _resolved_upload_url="https://upload-eu-par.gofile.io/uploadfile",
        cancel_event=None,
        limiter=SimpleNamespace(consume=lambda *a, **k: None),
        remaining=lambda end: 30.0,
        set_public=lambda *a, **k: None,
        session=SuNoLinkSess2,
    )
    r_su_nl = stream_upload(su_cached, io.BytesIO(b"abc"), "a.bin", public=True)
    assert "link" not in r_su_nl

    # 10. sync.py: page += 1 (70), 2 concurrent failing workers (203->exit),
    # sync_pull same-size different-md5 COLLISION (267->270), and sync_pull to_fetch==[] (288->296):
    monkeypatch.setattr(sync_mod, "MAX_SYNC_PAGES", 2)
    s_dir = tmp_path / "s_dir"
    s_dir.mkdir()
    (s_dir / "f1.txt").write_bytes(b"111")
    (s_dir / "f2.txt").write_bytes(b"222")
    (s_dir / "f3.txt").write_bytes(b"333")

    class SyncPagedFailClient:
        deadline = 30.0

        def require_owner(self) -> None:
            return None

        def remaining(self, end: float) -> float:
            return 30.0

        def info(self, folder_id: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
            if page == 1:
                kids = {
                    f"c{i}": {
                        "id": f"id{i}",
                        "type": "file",
                        "name": f"r{i}.bin",
                        "size": 1,
                        "md5": "00",
                    }
                    for i in range(1000)
                }
                return {
                    "data": {"type": "folder", "children": kids},
                    "metadata": {"hasNextPage": True},
                }
            return {"data": {"type": "folder", "children": {}}, "metadata": {"hasNextPage": False}}

        def upload(self, path: Path, **_: Any) -> dict[str, Any]:
            time.sleep(0.02)
            raise GofileError("NETWORK_ERROR", "both fail")

    with pytest.raises(GofileError):
        sync_push(SyncPagedFailClient(), s_dir, "rootfld", workers=2)

    p_dir2 = tmp_path / "p_dir2"
    p_dir2.mkdir()
    (p_dir2 / "eq.txt").write_bytes(b"abcd")
    eq_md5 = hashlib.md5(b"abcd", usedforsecurity=False).hexdigest()
    # All files already match -> to_fetch == [] (288->296):
    noop_pull = sync_pull(
        SimpleNamespace(
            deadline=30.0,
            walk=lambda *a, **k: [
                {"id": "1", "name": "eq.txt", "size": 4, "md5": eq_md5, "_parts": []}
            ],
        ),
        "c",
        p_dir2,
        dry_run=False,
    )
    assert noop_pull["downloaded"] == 0 and noop_pull["skipped"] == 1
    # Same size (4 bytes) but different MD5 -> COLLISION (267->270):
    with pytest.raises(GofileError) as col_md5:
        sync_pull(
            SimpleNamespace(
                deadline=30.0,
                walk=lambda *a, **k: [
                    {"id": "1", "name": "eq.txt", "size": 4, "md5": "0" * 32, "_parts": []}
                ],
            ),
            "c",
            p_dir2,
            dry_run=False,
        )
    assert col_md5.value.code == "COLLISION"
    monkeypatch.undo()

    # 11. upload_tree.py with workers=2: parallel error + skip (334, 340, 357, 368-380)
    # and resume with pending_items == [] (373->376):
    ut2_src = tmp_path / "ut2_src"
    ut2_src.mkdir()
    for idx in range(6):
        (ut2_src / f"f{idx}.txt").write_bytes(f"v{idx}".encode())

    c_ut2 = Gofile(token="tok", auth_mode="api")
    monkeypatch.setattr(
        c_ut2,
        "info",
        lambda code, **kw: (
            {
                "data": {
                    "id": code,
                    "type": "file",
                    "name": f"{code[3:]}.txt",
                    "size": 2,
                    "md5": hashlib.md5(f"v{code[-1]}".encode(), usedforsecurity=False).hexdigest(),
                }
            }
            if code.startswith("id-")
            else {"data": {"type": "folder", "children": {}}, "metadata": {"hasNextPage": False}}
        ),
    )

    # Run 1 (workers=2): unverified remote triggers INTEGRITY_ERROR & sibling worker cancellation:
    def fail_parallel_ut(path: Path, **kw: Any) -> dict[str, Any]:
        time.sleep(0.02)
        return {"file_id": "bad", "sha256": "wrong", "verified_remote": False}

    monkeypatch.setattr(c_ut2, "upload", fail_parallel_ut)
    r_fail = c_ut2.upload_tree(ut2_src, "dest2", tmp_path / "j_ut2_fail", workers=2)
    assert r_fail["failed"] == 1 and r_fail["error"]["code"] == "INTEGRITY_ERROR"

    # Also trigger lock-acquired `if first_error: return` (line 340) by blocking inside lock:
    import threading as _th

    gate = _th.Barrier(2)

    def race_first_error(path: Path, **kw: Any) -> dict[str, Any]:
        try:
            gate.wait(timeout=0.2)
        except Exception:
            pass
        raise GofileError("NETWORK_ERROR", "parallel fail")

    monkeypatch.setattr(c_ut2, "upload", race_first_error)
    r_fail2 = c_ut2.upload_tree(ut2_src, "dest2", tmp_path / "j_ut2_race", workers=2)
    assert r_fail2["failed"] == 1

    # Run 2 (workers=2): succeed all 6 files, then resume again with workers=2 so pending_items == []!
    def ok_parallel_ut(path: Path, **kw: Any) -> dict[str, Any]:
        p = Path(path)
        raw_b = p.read_bytes()
        stem = p.stem  # f0..f5
        return {
            "file_id": f"id-{stem}",
            "sha256": hashlib.sha256(raw_b).hexdigest(),
            "md5": hashlib.md5(raw_b, usedforsecurity=False).hexdigest(),
            "verified_remote": True,
        }

    monkeypatch.setattr(c_ut2, "upload", ok_parallel_ut)
    j_ok2 = tmp_path / "j_ut2_ok"
    r_done1 = c_ut2.upload_tree(ut2_src, "dest2", j_ok2, workers=2)
    assert r_done1["failed"] == 0 and r_done1["completed"] == 6
    r_done2 = c_ut2.upload_tree(ut2_src, "dest2", j_ok2, resume=True, workers=2)
    assert r_done2["failed"] == 0 and r_done2["completed"] == 6
