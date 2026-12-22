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
    """Generate the website token in a separate Chromium process.

    The generator runs without regex secret extraction, Node `vm`, persistent profiles, or host
    credentials, and the browser must be installed explicitly. API access gates are treated as
    authoritative.
    """

    def __init__(
        self,
        proxy: Optional[str] = None,
        sandbox: bool = True,
        proxy_prefix: Optional[str] = None,
    ) -> None:
        self.proxy = proxy
        self.proxy_prefix = proxy_prefix
        self.sandbox = sandbox
        self.script_sha256: Optional[str] = None
        self.cache: Optional[tuple[tuple[str, int, int], float, str]] = None

    def _spawn_browser(
        self, token: str, timeout: float, window_offset: int = 0
    ) -> tuple[str, Optional[str]]:
        """Run the browser worker subprocess; return `(website_token, script_sha256)`."""
        try:
            result = subprocess.run(
                [sys.executable, "-m", "gofile_tool.authentication.browser"],
                input=json.dumps(
                    {
                        "token": token,
                        "proxy": self.proxy,
                        "proxy_prefix": self.proxy_prefix,
                        "ua": UA,
                        "language": LANG,
                        "sandbox": self.sandbox,
                        "timeout_ms": max(100, int((timeout - 2) * 1000)),
                        "window_offset_ms": int(window_offset) * 14400 * 1000,
                    }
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
            # Expose only a digest in the expected format; never echo credentials known to this
            # call.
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
                return wt, digest
            return wt, None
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

    def get(self, token: str, timeout: float = 45, window_offset: int = 0) -> str:
        """Return a cached or freshly generated website token from the browser worker."""
        now = time.time()
        key = (token, int(now // 14400), int(window_offset))
        if self.cache and self.cache[0] == key and now - self.cache[1] < 600:
            return self.cache[2]
        wt, script_sha256 = self._spawn_browser(token, timeout, window_offset=window_offset)
        self.script_sha256 = script_sha256
        self.cache = (key, now, wt)
        return wt

    def invalidate(self) -> None:
        """Drop the cached website token."""
        self.cache = None


class AutoTokenProvider:
    """Try QuickJS first (no browser dependencies), then fall back to Chromium."""

    def __init__(
        self,
        proxy: Optional[str] = None,
        sandbox: bool = True,
        proxy_prefix: Optional[str] = None,
        ca_bundle: Optional[str] = None,
    ) -> None:
        from gofile_tool.authentication.quickjs_provider import QuickJSTokenProvider

        self.ca_bundle = ca_bundle
        self.quickjs = QuickJSTokenProvider(
            proxy=proxy,
            proxy_prefix=proxy_prefix,
            ca_bundle=ca_bundle,
            ua=UA,
            language=LANG,
        )
        self.browser = BrowserTokenProvider(proxy=proxy, sandbox=sandbox, proxy_prefix=proxy_prefix)
        self.script_sha256: Optional[str] = None
        self.backend: Optional[str] = None
        self._fallback_notified = False

    def get(self, token: str, timeout: float = 45, window_offset: int = 0) -> str:
        """Return a website token from QuickJS, falling back to the browser provider."""
        try:
            wt = self.quickjs.get(token, timeout=min(timeout, 15), window_offset=window_offset)
            self.script_sha256 = self.quickjs.script_sha256
            self.backend = "quickjs"
            return wt
        except GofileError:
            if self.ca_bundle:
                # Chromium does not honor the explicit Requests CA bundle; failing closed is
                # preferable to silently using a different trust store.
                raise
            wt = self.browser.get(token, timeout=timeout, window_offset=window_offset)
            self.script_sha256 = self.browser.script_sha256
            self.backend = "browser"
            if not self._fallback_notified:
                # The fallback stays available (documented `auto` behavior) but must not be
                # silent: a browser run costs hundreds of MB and seconds of startup.
                self._fallback_notified = True
                print(
                    "gft-notice: quickjs token provider unavailable — used the browser provider; "
                    "install 'gofile-tool[quickjs]' for ~80 ms tokens or pass --auth-mode quickjs",
                    file=sys.stderr,
                    flush=True,
                )
            return wt

    def invalidate(self) -> None:
        """Drop the cached website tokens of both providers."""
        self.quickjs.invalidate()
        self.browser.invalidate()


def build_token_provider(
    auth_mode: str,
    proxy: Optional[str] = None,
    sandbox: bool = True,
    *,
    proxy_prefix: Optional[str] = None,
    ca_bundle: Optional[str] = None,
) -> Any:
    """Return the provider for `auth_mode`: `quickjs`, `auto`, or the browser."""
    if auth_mode == "quickjs":
        from gofile_tool.authentication.quickjs_provider import QuickJSTokenProvider

        return QuickJSTokenProvider(
            proxy=proxy,
            proxy_prefix=proxy_prefix,
            ca_bundle=ca_bundle,
            ua=UA,
            language=LANG,
        )
    if auth_mode == "auto":
        return AutoTokenProvider(
            proxy=proxy,
            sandbox=sandbox,
            proxy_prefix=proxy_prefix,
            ca_bundle=ca_bundle,
        )
    if auth_mode == "browser" and ca_bundle is not None:
        raise GofileError(
            "INVALID_INPUT",
            "The browser token provider does not support a custom CA bundle; use --auth-mode quickjs or api",
        )
    return BrowserTokenProvider(proxy=proxy, sandbox=sandbox, proxy_prefix=proxy_prefix)
