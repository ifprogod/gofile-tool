"""Run the short-lived internal provider. Never print account tokens or script output."""

import hashlib
import html
import json
import sys
from typing import TYPE_CHECKING, Any, Optional, cast
from urllib.parse import unquote, urlsplit

if TYPE_CHECKING:
    from playwright.sync_api import Route


def _install_window_offset(context: Any, data: dict[str, Any]) -> None:
    """Shift `Date.now` before any page script runs so `wt.obf.js` signs an adjacent window."""
    offset_ms = int(data.get("window_offset_ms") or 0)
    if offset_ms:
        context.add_init_script(
            "(() => { const real = Date.now.bind(Date); "
            f"Date.now = () => real() + {offset_ms}; }})();"
        )


def run(data: dict[str, Any]) -> dict[str, Any]:
    """Generate one website token in headless Chromium and return it with the script digest."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        launch: dict[str, Any] = {"headless": True, "chromium_sandbox": data.get("sandbox", True)}
        if data.get("proxy"):
            u = urlsplit(data["proxy"])
            # Use Chromium's socks5 spelling for remote DNS; Requests uses socks5h.
            scheme = "socks5" if u.scheme == "socks5h" else u.scheme
            # Rely on Transport to validate proxy hosts; this cast is static only.
            hostname = cast(str, u.hostname)
            host = ("[" + hostname + "]") if ":" in hostname else hostname
            proxy = {"server": f"{scheme}://{host}:{u.port}"}
            if u.username:
                proxy["username"] = unquote(u.username)
            if u.password:
                proxy["password"] = unquote(u.password)
            launch["proxy"] = proxy
        browser = p.chromium.launch(**launch)
        try:
            context = browser.new_context(
                user_agent=data["ua"],
                locale=data["language"],
                accept_downloads=False,
                service_workers="block",
            )
            _install_window_offset(context, data)
            script_hash: list[Optional[str]] = [None]

            proxy_prefix = data.get("proxy_prefix") or ""
            if proxy_prefix:
                from gofile_tool.api.transport.config import validated_proxy_prefix

                proxy_prefix = validated_proxy_prefix(proxy_prefix) or ""
            origin_url = "https://gofile.io/"
            script_url = "https://gofile.io/js/wt.obf.js"
            fetch_script_url = proxy_prefix + script_url if proxy_prefix else script_url

            def route(r: "Route") -> None:
                """Serve only the Gofile page and its token script; abort every other request."""
                if r.request.url == origin_url:
                    r.fulfill(
                        status=200,
                        content_type="text/html",
                        body=(
                            '<!doctype html><script src="'
                            + html.escape(script_url, quote=True)
                            + '"></script>'
                        ),
                    )
                elif r.request.url == script_url:
                    response = (
                        r.fetch(url=fetch_script_url, max_redirects=0)
                        if proxy_prefix
                        else r.fetch(max_redirects=0)
                    )
                    body = response.body()
                    if response.status != 200 or len(body) > 8 * 1024 * 1024:
                        r.abort()
                        return
                    script_hash[0] = hashlib.sha256(body).hexdigest()
                    r.fulfill(response=response, body=body)
                else:
                    r.abort()

            context.route("**/*", route)
            page = context.new_page()
            page.set_default_timeout(data["timeout_ms"])
            page.goto(origin_url, wait_until="load")
            page.wait_for_function("typeof globalThis.generateWT === 'function'")
            wt = page.evaluate("(token) => globalThis.generateWT(token)", data["token"])
            return {"wt": wt, "script_sha256": script_hash[0]}
        finally:
            browser.close()


def main() -> int:
    """Read one request from stdin, print the result as JSON, and return the exit code."""
    try:
        wt = run(json.load(sys.stdin))
        print(json.dumps(wt))
        return 0
    except Exception:
        print(json.dumps({"error": "Browser generator unavailable"}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
