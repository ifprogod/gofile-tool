"""Token provider branches: pool iteration and a QuickJS proxy without a password."""

from __future__ import annotations

from pathlib import Path

import pytest

import gofile_tool
from gofile_tool import TokenPool
from gofile_tool.authentication.quickjs_provider import QuickJSTokenProvider


def test_token_pool_iterates_in_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    # 1. TokenPool.__iter__:
    tp = TokenPool(["t1", "t2"])
    assert list(tp) == ["t1", "t2"]


def test_quickjs_provider_without_a_proxy_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 2. QuickJS proxy with username and no password (`part` None branch):
    p_nopa = QuickJSTokenProvider(proxy="http://useronly@127.0.0.1:8080")
    monkeypatch.setattr(
        p_nopa, "_fetch_script", lambda timeout: b"function generateWT(t) { return 'wt-' + t; }"
    )
    assert p_nopa.get("tokx") == "wt-tokx"


def test_token_pool_length_and_lazy_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    # 1. Lazy TokenPool export on top-level gofile_tool
    pool = TokenPool(["t1", "t2"])
    assert len(pool) == 2 and gofile_tool.TokenPool is TokenPool
