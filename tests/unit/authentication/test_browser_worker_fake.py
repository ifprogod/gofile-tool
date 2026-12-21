"""Mock browser protocol tests; actual Chromium smoke is recorded separately."""

import sys
from types import ModuleType
from unittest.mock import Mock

import pytest

from gofile_tool.authentication.browser import run


@pytest.mark.parametrize("sandbox", [True, False])
@pytest.mark.parametrize("proxy", [None, "socks5h://127.0.0.1:9050", "http://u:p@[::1]:8888"])
@pytest.mark.parametrize("proxy_prefix", [None, "https://proxy.example/gofile"])
@pytest.mark.parametrize("script_status", [200, 404])
def test_browser_route_policy_and_options(monkeypatch, sandbox, proxy, proxy_prefix, script_status):
    script = Mock(status=script_status)
    script.body.return_value = b"official-fixture"
    context = Mock()
    page = Mock()
    page.evaluate.return_value = "signature"
    context.new_page.return_value = page
    observed = []

    def routes(pattern, callback):
        for url in [
            "https://gofile.io/",
            "https://gofile.io/js/wt.obf.js",
            "https://attacker.example/",
            "http://127.0.0.1/private",
        ]:
            r = Mock()
            r.request.url = url
            r.fetch.return_value = script
            callback(r)
            observed.append((url, r))

    context.route.side_effect = routes
    browser = Mock()
    browser.new_context.return_value = context
    pw = Mock()
    pw.chromium.launch.return_value = browser
    manager = Mock()
    manager.__enter__ = Mock(return_value=pw)
    manager.__exit__ = Mock(return_value=False)
    package = ModuleType("playwright")
    module = ModuleType("playwright.sync_api")
    module.sync_playwright = lambda: manager
    monkeypatch.setitem(sys.modules, "playwright", package)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", module)
    result = run(
        {
            "token": "fixture-token",
            "ua": "fixture-ua",
            "language": "en-US",
            "sandbox": sandbox,
            "timeout_ms": 1000,
            "proxy": proxy,
            "proxy_prefix": proxy_prefix,
        }
    )
    assert result["wt"] == "signature"
    if script_status == 200:
        assert len(result["script_sha256"]) == 64
    else:
        observed[1][1].abort.assert_called_once()
    assert pw.chromium.launch.call_args.kwargs["chromium_sandbox"] is sandbox
    page.goto.assert_called_once_with("https://gofile.io/", wait_until="load")
    if proxy_prefix:
        body = observed[0][1].fulfill.call_args.kwargs["body"]
        assert "https://gofile.io/js/wt.obf.js" in body
        observed[1][1].fetch.assert_called_once_with(
            url=proxy_prefix + "/https://gofile.io/js/wt.obf.js", max_redirects=0
        )
    if proxy and "u:p" in proxy:
        assert pw.chromium.launch.call_args.kwargs["proxy"]["username"] == "u"
    for _, route in observed[2:]:
        route.abort.assert_called_once()
    if not proxy_prefix:
        observed[1][1].fetch.assert_called_once_with(max_redirects=0)
    browser.close.assert_called_once()


def test_browser_worker_main_success_and_failure(monkeypatch, capsys):
    import io

    from gofile_tool.authentication import browser

    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    monkeypatch.setattr(browser, "run", lambda value: {"wt": "signature"})
    assert browser.main() == 0
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    monkeypatch.setattr(browser, "run", Mock(side_effect=RuntimeError("browser unavailable")))
    assert browser.main() == 1


def test_browser_window_offset_installs_init_script(monkeypatch):
    context = Mock()
    page = Mock()
    page.evaluate.return_value = "signature"
    context.new_page.return_value = page
    browser = Mock()
    browser.new_context.return_value = context
    pw = Mock()
    pw.chromium.launch.return_value = browser
    manager = Mock()
    manager.__enter__ = Mock(return_value=pw)
    manager.__exit__ = Mock(return_value=False)
    package = ModuleType("playwright")
    module = ModuleType("playwright.sync_api")
    module.sync_playwright = lambda: manager
    monkeypatch.setitem(sys.modules, "playwright", package)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", module)
    result = run(
        {
            "token": "fixture-token",
            "ua": "fixture-ua",
            "language": "en-US",
            "sandbox": True,
            "timeout_ms": 1000,
            "proxy": None,
            "proxy_prefix": None,
            "window_offset_ms": -14400000,
        }
    )
    assert result["wt"] == "signature"
    script = context.add_init_script.call_args.args[0]
    assert "-14400000" in script


def test_browser_module_entrypoint_when_dependency_unavailable(monkeypatch, capsys):
    import io
    import runpy

    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    monkeypatch.delitem(sys.modules, "gofile_tool.authentication.browser", raising=False)
    with pytest.raises(SystemExit) as error:
        runpy.run_module("gofile_tool.authentication.browser", run_name="__main__")
    assert error.value.code == 1
