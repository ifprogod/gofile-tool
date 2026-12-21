"""Evaluate Gofile's website-token script inside a memory-bounded QuickJS sandbox.

Unlike Node's `vm`, `quickjs.Context` exposes no OS, filesystem, process, or network bindings in
`globalThis` and enforces hard C-level memory and CPU time caps, without a 500 MiB Chromium binary
or X11/GTK shared libraries.
"""

import hashlib
import re
import time
from typing import Any, Optional
from urllib.parse import unquote, urlsplit

import requests

from gofile_tool.errors import GofileError

WT_SCRIPT_URL = "https://gofile.io/js/wt.obf.js"
MAX_SCRIPT_BYTES = 8 * 1024 * 1024
QUICKJS_MEMORY_LIMIT = 64 * 1024 * 1024


class QuickJSTokenProvider:
    """Acquire `X-Website-Token` using an isolated QuickJS runtime (64 MiB cap)."""

    def __init__(
        self,
        proxy: Optional[str] = None,
        *,
        proxy_prefix: Optional[str] = None,
        ca_bundle: Optional[str] = None,
        ua: str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        language: str = "en-US",
    ) -> None:
        from gofile_tool.api.transport.config import validated_proxy_prefix

        self.proxy = proxy
        self.proxy_prefix = validated_proxy_prefix(proxy_prefix)
        self.ca_bundle = ca_bundle
        self.ua = ua
        self.language = language
        self.script_sha256: Optional[str] = None
        self.cache: Optional[tuple[tuple[str, int, int], float, str]] = None

    def _fetch_script(self, timeout: float) -> bytes:
        with requests.Session() as session:
            if self.proxy or self.proxy_prefix:
                session.trust_env = False
            if self.proxy:
                session.proxies = {"http": self.proxy, "https": self.proxy}
            if self.ca_bundle:
                session.verify = self.ca_bundle
            session.headers.update({"User-Agent": self.ua, "Accept-Language": "en-US,en;q=0.9"})
            target_url = self.proxy_prefix + WT_SCRIPT_URL if self.proxy_prefix else WT_SCRIPT_URL
            with session.get(
                target_url,
                stream=True,
                timeout=max(0.5, timeout),
                allow_redirects=False,
            ) as response:
                if response.status_code != 200:
                    raise ValueError(f"Unexpected script status {response.status_code}")
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_content(65536):
                    if chunk:
                        total += len(chunk)
                        if total > MAX_SCRIPT_BYTES:
                            raise ValueError("Website token script exceeds 8 MiB safety cap")
                        chunks.append(chunk)
                return b"".join(chunks)

    def _evaluate(
        self, script_text: str, token: str, timeout: float, window_offset: int = 0
    ) -> str:
        import importlib

        quickjs: Any = importlib.import_module("quickjs")
        ctx: Any = quickjs.Context()
        ctx.set_memory_limit(QUICKJS_MEMORY_LIMIT)
        ctx.set_time_limit(max(0.5, min(5.0, timeout)))
        import json

        prelude = (
            f"var navigator = {{userAgent: {json.dumps(self.ua)}, language: {json.dumps(self.language)}}};"
            "var window = globalThis; var self = globalThis;"
        )
        if window_offset:
            # wt.obf.js derives the 4-hour bucket from Date.now; shifting it generates the
            # token for an adjacent window when the server clock disagrees at the boundary.
            prelude += (
                "var __gftRealNow = Date.now;"
                f"Date.now = function() {{ return __gftRealNow() + ({int(window_offset)} * 14400000); }};"
            )
        ctx.eval(prelude)
        ctx.eval(script_text)
        fn = ctx.get("generateWT")
        wt = fn(token)
        if not isinstance(wt, str) or not wt or len(wt) > 4096:
            raise ValueError("Invalid website token output from QuickJS")
        return wt

    def get(self, token: str, timeout: float = 45, window_offset: int = 0) -> str:
        """Return a cached or freshly generated website token from the sandboxed QuickJS script."""
        now = time.time()
        key = (token, int(now // 14400), int(window_offset))
        if self.cache and self.cache[0] == key and now - self.cache[1] < 600:
            return self.cache[2]
        try:
            body = self._fetch_script(timeout)
            digest = hashlib.sha256(body).hexdigest()
            wt = self._evaluate(body.decode("utf-8"), token, timeout, window_offset)
            secrets = [token, wt]
            if self.proxy:
                try:
                    parsed_proxy = urlsplit(self.proxy)
                    for part in (parsed_proxy.username, parsed_proxy.password):
                        if part:
                            secrets.extend((part, unquote(part)))
                except (TypeError, ValueError):
                    digest = ""
            if re.fullmatch(r"[0-9a-f]{64}", digest) and not any(
                isinstance(secret, str) and secret and secret in digest for secret in secrets
            ):
                self.script_sha256 = digest
            else:
                self.script_sha256 = None
        except Exception:
            raise GofileError(
                "WEBSITE_TOKEN_UNAVAILABLE",
                "QuickJS token provider unavailable. Install `pip install 'gofile-tool[quickjs]'` "
                "or switch to `--auth-mode browser` / `--auth-mode auto`.",
            ) from None
        self.cache = (key, now, wt)
        return wt

    def invalidate(self) -> None:
        """Drop the cached website token."""
        self.cache = None
