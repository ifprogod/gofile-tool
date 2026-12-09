"""Acquire website tokens in isolation, scope caches, and support QuickJS/Browser auto-fallback."""

import json
import re
import subprocess  # nosec B404  # isolated browser worker requires process supervision
import sys
import time
from typing import Any, Optional
from urllib.parse import unquote, urlsplit

from gofile_tool.errors import GofileError

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
LANG = "en-US"
AUTH_MODES = ("browser", "quickjs", "auto", "api")


class BrowserTokenProvider:
    """Run the current public website generator in a separate browser process.

    Avoid regex secret extraction, Node vm, persistent profiles, and host credentials.
    Require explicit browser installation. Treat API access gates as authoritative.
    """

    def __init__(self, proxy: Optional[str] = None, sandbox: bool = True) -> None:
        self.proxy = proxy
        self.sandbox = sandbox
        self.script_sha256: Optional[str] = None
        self.cache: Optional[tuple[tuple[str, int], float, str]] = None

    def get(self, token: str, timeout: float = 45) -> str:
        """Return a cached or freshly generated website token from the browser worker."""
        now = time.time()
        key = (token, int(now // 14400))
        if self.cache and self.cache[0] == key and now - self.cache[1] < 600:
            return self.cache[2]
        try:
            result = subprocess.run(
                [sys.executable, "-m", "gofile_tool.authentication.browser"],
                input=json.dumps(
                    dict(
                        token=token,
                        proxy=self.proxy,
                        ua=UA,
                        language=LANG,
                        sandbox=self.sandbox,
                        timeout_ms=max(100, int((timeout - 2) * 1000)),
                    )
                ),
                text=True,
                capture_output=True,
                shell=False,  # nosec B603  # fixed interpreter/module; secrets go through stdin
                timeout=max(0.1, timeout),
            )
            data = json.loads(result.stdout)
            if result.returncode or not data.get("wt"):
                raise ValueError(data.get("error", "Browser provider failed"))
            wt = data["wt"]
            if not isinstance(wt, str) or not wt or len(wt) > 4096:
                raise ValueError("Invalid website token response")
            # Treat the worker result as a boundary: expose only a digest in the expected format,
            # and never echo credentials known to this call.
            digest = data.get("script_sha256")
            secrets = [token, wt]
            if self.proxy:
                try:
                    parsed_proxy = urlsplit(self.proxy)
                    for part in (parsed_proxy.username, parsed_proxy.password):
                        if part:
                            secrets.extend((part, unquote(part)))
                except (TypeError, ValueError):
                    digest = None
            if (
                isinstance(digest, str)
                and re.fullmatch(r"[0-9a-f]{64}", digest)
                and not any(
                    isinstance(secret, str) and secret and secret in digest for secret in secrets
                )
            ):
                self.script_sha256 = digest
            else:
                self.script_sha256 = None
        except subprocess.TimeoutExpired:
            raise GofileError(
                "WEBSITE_TOKEN_UNAVAILABLE", "Browser token provider timed out"
            ) from None
        except Exception:
            raise GofileError(
                "WEBSITE_TOKEN_UNAVAILABLE",
                "Browser token provider unavailable. Install gofile-tool[browser] and run "
                "`python -m playwright install chromium`; on Linux, install system dependencies with "
                "`python -m playwright install-deps chromium` (may need administrator privileges). "
                "Check Chromium sandbox support; only in an isolated container, explicitly opt in to --browser-no-sandbox. "
                "The website generator may also have changed.",
            ) from None
        self.cache = (key, now, wt)
        return wt

    def invalidate(self) -> None:
        """Drop the cached website token."""
        self.cache = None


class AutoTokenProvider:
    """Try QuickJS first (~80 ms, no browser deps), then fall back to Chromium."""

    def __init__(self, proxy: Optional[str] = None, sandbox: bool = True) -> None:
        from gofile_tool.authentication.quickjs_provider import QuickJSTokenProvider

        self.quickjs = QuickJSTokenProvider(proxy=proxy, ua=UA, language=LANG)
        self.browser = BrowserTokenProvider(proxy=proxy, sandbox=sandbox)
        self.script_sha256: Optional[str] = None
        self.backend: Optional[str] = None

    def get(self, token: str, timeout: float = 45) -> str:
        """Return a website token from QuickJS, falling back to the browser provider."""
        try:
            wt = self.quickjs.get(token, timeout=min(timeout, 15))
            self.script_sha256 = self.quickjs.script_sha256
            self.backend = "quickjs"
            return wt
        except GofileError:
            wt = self.browser.get(token, timeout=timeout)
            self.script_sha256 = self.browser.script_sha256
            self.backend = "browser"
            return wt

    def invalidate(self) -> None:
        """Drop the cached website tokens of both providers."""
        self.quickjs.invalidate()
        self.browser.invalidate()


def build_token_provider(auth_mode: str, proxy: Optional[str] = None, sandbox: bool = True) -> Any:
    """Return the provider for `auth_mode`: `quickjs`, `auto`, or the browser."""
    if auth_mode == "quickjs":
        from gofile_tool.authentication.quickjs_provider import QuickJSTokenProvider

        return QuickJSTokenProvider(proxy=proxy, ua=UA, language=LANG)
    if auth_mode == "auto":
        return AutoTokenProvider(proxy=proxy, sandbox=sandbox)
    return BrowserTokenProvider(proxy=proxy, sandbox=sandbox)
