"""`gft link-info` (offline link/code parsing) and `gft update-check` (PyPI release probe).

`link-info` never touches the network: it answers what a string *is* — a Gofile share URL, a raw
content code, or neither — before another command spends a request on it. `update-check` makes one
fixed HTTPS request with redirects disabled and compares the published release with the installed
package.
"""

from __future__ import annotations

import re
from argparse import Namespace
from typing import Any
from urllib.parse import parse_qs, urlsplit

from gofile_tool import __version__
from gofile_tool.errors import GofileError

PYPI_JSON_URL = "https://pypi.org/pypi/gofile-tool/json"
PYPI_PROJECT_URL = "https://pypi.org/project/gofile-tool/"
SHARE_HOSTS = frozenset({"gofile.io", "www.gofile.io"})
_CODE = re.compile(r"^[A-Za-z0-9]{6,32}$")
_RELEASE = re.compile(r"^(\d+(?:\.\d+)*)")


def parse_link(value: str) -> dict[str, Any]:
    """Describe a share URL or content code without resolving it."""
    text = (value or "").strip()
    if not text:
        raise GofileError("INVALID_INPUT", "link-info requires a share URL or content code")
    head = text.split("/", 1)[0]
    if "://" in text or text.startswith("www.") or ("/" in text and "." in head):
        # `gofile.io/d/CODE` and `www.gofile.io/d/CODE` are how share links arrive when copied
        # without a scheme; a bare code never contains a slash.
        return _parse_url(text)
    if _CODE.match(text):
        return {
            "input": text,
            "kind": "code",
            "code": text,
            "url": "https://gofile.io/d/" + text,
            "host": None,
            "valid": True,
            "exists": "unknown (no request made)",
        }
    raise GofileError(
        "INVALID_INPUT",
        "Not a Gofile share URL or content code: expected https://gofile.io/d/CODE "
        "or a 6-32 character alphanumeric code",
    )


def _share_parts(text: str) -> Any:
    """Split a share URL, rejecting another scheme or host before any lookup."""
    parts = urlsplit(text if "://" in text else "https://" + text)
    if parts.scheme not in ("http", "https"):
        raise GofileError("INVALID_INPUT", f"Unsupported URL scheme: {parts.scheme or '<none>'}")
    host = (parts.hostname or "").lower()
    if host not in SHARE_HOSTS:
        raise GofileError("INVALID_INPUT", f"Not a Gofile share URL host: {host or '<none>'}")
    return parts


def _code_from_path(parts: Any) -> tuple[str, int]:
    """Return the content code and the path-segment count it was read from."""
    segments = [segment for segment in parts.path.split("/") if segment]
    if segments[:1] == ["d"] and len(segments) > 1:
        return segments[1], len(segments)
    if not segments:
        query = parse_qs(parts.query)
        return (query.get("c") or query.get("code") or [""])[0], 0
    return "", len(segments)


def _parse_url(text: str) -> dict[str, Any]:
    parts = _share_parts(text)
    code, segments = _code_from_path(parts)
    if not code:
        raise GofileError(
            "INVALID_INPUT",
            "Gofile share URL without a content code: expected https://gofile.io/d/CODE",
        )
    if not _CODE.match(code):
        raise GofileError("INVALID_INPUT", f"Share URL code is not a content code: {code[:64]}")
    return {
        "input": text,
        "kind": "url",
        "code": code,
        "url": "https://gofile.io/d/" + code,
        "host": (parts.hostname or "").lower(),
        "valid": True,
        "trailing_segments": segments > 2,
        "exists": "unknown (no request made)",
    }


def _version_key(version: str) -> tuple[tuple[int, ...], int]:
    """Return a comparable key: numeric release parts, then pre-release marker (1 = final)."""
    match = _RELEASE.match(version.strip())
    if not match:
        return (), 0
    release = tuple(int(part) for part in match.group(1).split("."))
    final = 1 if match.group(1) == version.strip() else 0
    return release, final


def compare_versions(current: str, latest: str) -> bool:
    """Return True when `latest` is newer than `current`."""
    return _version_key(latest) > _version_key(current)


_REDIRECTS = (301, 302, 303, 307, 308)


def _fetch_pypi(get: Any, timeout: float) -> Any:
    """Fetch the release document once; redirects and transport failures stay explicit."""
    try:
        response = get(PYPI_JSON_URL, timeout=timeout, allow_redirects=False)
    except Exception as cause:  # requests raises a wide family; none may leak a URL body
        raise GofileError(
            "NETWORK_ERROR", f"Could not reach PyPI: {type(cause).__name__}"
        ) from None
    status = getattr(response, "status_code", 0)
    if status in _REDIRECTS:
        raise GofileError("NETWORK_ERROR", "PyPI answered with a redirect; refusing to follow it")
    if status == 404:
        raise GofileError("NOT_FOUND", "PyPI has no project named gofile-tool")
    if status != 200:
        raise GofileError("NETWORK_ERROR", f"PyPI answered HTTP {status}")
    try:
        return response.json()
    except ValueError:
        raise GofileError("SCHEMA_ERROR", "PyPI returned a non-JSON document") from None


def _latest_release(document: Any) -> str:
    """Return `info.version` from the release document, or fail with SCHEMA_ERROR."""
    info = document.get("info") if isinstance(document, dict) else None
    latest = info.get("version") if isinstance(info, dict) else None
    if not isinstance(latest, str) or not latest:
        raise GofileError("SCHEMA_ERROR", "PyPI response has no info.version")
    return latest


def update_check(timeout: float = 10.0, *, opener: Any = None) -> dict[str, Any]:
    """Ask PyPI for the newest release and compare it with the installed package.

    One request, no redirects, no token, no Gofile client; the response body is never echoed.
    """
    import requests

    latest = _latest_release(_fetch_pypi(opener or requests.get, timeout))
    return {
        "current": __version__,
        "latest": latest,
        "update_available": compare_versions(__version__, latest),
        "project_url": PYPI_PROJECT_URL,
        "source": PYPI_JSON_URL,
        "install_command": "python -m pip install --upgrade gofile-tool",
    }


def run_link_and_update(args: Namespace) -> dict[str, Any]:
    """Run `link-info` or `update-check` and return the payload."""
    if args.cmd == "link-info":
        return parse_link(str(getattr(args, "target", "") or ""))
    return update_check(float(getattr(args, "timeout", 10.0)))
