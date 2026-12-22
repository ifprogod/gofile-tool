"""Authentication branches: auto fallback, QuickJS builder and errors, token pool."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import pytest

import gofile_tool.authentication.provider as provider_mod
import gofile_tool.authentication.quickjs_provider as qjs_mod
import gofile_tool.authentication.token_pool as pool_mod
from gofile_tool import GofileError, TokenPool
from gofile_tool.authentication.provider import AutoTokenProvider, build_token_provider
from gofile_tool.authentication.quickjs_provider import QuickJSTokenProvider
from gofile_tool.authentication.token_pool import read_token_pool_file


def test_provider_auto_fallback_and_quickjs_builder(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    qjs = build_token_provider("quickjs")
    assert isinstance(qjs, QuickJSTokenProvider)

    auto = AutoTokenProvider()
    monkeypatch.setattr(
        auto.quickjs,
        "get",
        lambda token, timeout=15, window_offset=0: (_ for _ in ()).throw(
            GofileError("WEBSITE_TOKEN_UNAVAILABLE", "x")
        ),
    )
    auto.browser.script_sha256 = "a" * 64
    monkeypatch.setattr(
        auto.browser, "get", lambda token, timeout=45, window_offset=0: "browser-wt"
    )
    assert auto.get("tok123") == "browser-wt"
    assert auto.backend == "browser"
    assert auto.script_sha256 == "a" * 64
    # The fallback must announce itself once on stderr (PR #101), then stay quiet.
    first = capsys.readouterr().err
    assert "gft-notice:" in first and "gofile-tool[quickjs]" in first
    assert auto.get("tok456") == "browser-wt"
    assert "gft-notice:" not in capsys.readouterr().err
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


def test_auto_provider_does_not_change_ca_trust_on_browser_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auto = AutoTokenProvider(ca_bundle="/trusted/private-ca.pem")
    monkeypatch.setattr(
        auto.quickjs,
        "get",
        lambda token, timeout=15, window_offset=0: (_ for _ in ()).throw(
            GofileError("WEBSITE_TOKEN_UNAVAILABLE", "quickjs unavailable")
        ),
    )
    browser_calls: list[str] = []
    monkeypatch.setattr(
        auto.browser, "get", lambda token, timeout=45, window_offset=0: browser_calls.append(token)
    )
    with pytest.raises(GofileError, match="quickjs unavailable"):
        auto.get("fixture-token")
    assert browser_calls == []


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
