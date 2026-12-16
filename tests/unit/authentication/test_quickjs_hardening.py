"""Hardening tests for QuickJSTokenProvider: prefix validation (F004) and JS prelude safety (F003)."""

import pytest

from gofile_tool.authentication.quickjs_provider import WT_SCRIPT_URL, QuickJSTokenProvider
from gofile_tool.errors import GofileError


def test_constructor_rejects_non_https_proxy_prefix() -> None:
    """F004: a direct construction must not accept file:// or other non-HTTPS prefixes."""
    with pytest.raises(GofileError) as exc:
        QuickJSTokenProvider(proxy_prefix="file:///etc/passwd?")
    assert exc.value.code == "INVALID_INPUT"


def test_constructor_rejects_malformed_proxy_prefix() -> None:
    with pytest.raises(GofileError) as exc:
        QuickJSTokenProvider(proxy_prefix="https://[::1:8080")
    assert exc.value.code == "INVALID_INPUT"


def test_constructor_accepts_https_prefix_and_normalizes_empty() -> None:
    provider = QuickJSTokenProvider(proxy_prefix="https://proxy.example/gofile/")
    assert provider.proxy_prefix == "https://proxy.example/gofile/"
    empty = QuickJSTokenProvider(proxy_prefix="")
    assert empty.proxy_prefix is None


def test_prelude_round_trips_non_bmp_and_control_input() -> None:
    """F003: ua/language must survive the provider's own prelude through the JS parser.

    Python repr() renders U+1D173 as ``\\U0001d173`` (a Python-only escape); the JS parser reads
    that as the literal text ``U0001d173``. json.dumps() emits a surrogate pair instead.
    """
    pytest.importorskip("quickjs")
    import json

    import quickjs

    ua = "x\U0001d173y\"'\\"
    language = "vi z"
    provider = QuickJSTokenProvider(ua=ua, language=language)
    script = "function generateWT(token) { return navigator.userAgent + '|' + navigator.language + '|' + token; }"
    out = provider._evaluate(script, "tok", 5.0)
    assert out == f"{ua}|{language}|tok"
    # Independent sandbox check: the same literals must survive a bare JS parse.
    ctx = quickjs.Context()
    ctx.eval(f"var navigator = {{userAgent: {json.dumps(ua)}, language: {json.dumps(language)}}};")
    assert ctx.eval("navigator.userAgent") == ua
    assert ctx.eval("navigator.language") == language


def test_fetch_script_prefix_concatenation_uses_validated_value() -> None:
    """After validation the concatenation target must keep the https:// prefix."""
    provider = QuickJSTokenProvider(proxy_prefix="https://proxy.example/gofile/")
    assert provider.proxy_prefix is not None
    assert (provider.proxy_prefix + WT_SCRIPT_URL) == (
        "https://proxy.example/gofile/" + WT_SCRIPT_URL
    )
