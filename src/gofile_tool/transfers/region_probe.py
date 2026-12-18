"""RTT probing of Gofile store hosts for `download --region-probe`.

Gofile file metadata lists candidate storage servers (`servers: ["store-1", ...]`)
alongside the selected download link. With `--region-probe`, the transfer start
measures a plain HTTPS round-trip to each candidate and rewrites the link host to
the fastest one. Probes are unauthenticated, carry no account credentials, and
only accept single DNS labels under `gofile.io` (SSRF allowlist by construction).
Mid-transfer failover is deliberately out of scope: it needs hash verification
(`REGION_INCONSISTENT`) and a live-API survey first.
"""

from __future__ import annotations

import re
import time
from typing import Callable, Optional
from urllib.parse import urlsplit, urlunsplit

import requests

from gofile_tool.errors import GofileError

# Single DNS label: letters/digits/hyphens, no dots, no underscores, <=63 chars.
_STORE_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_PROBE_TIMEOUT_S = 3.0


def candidate_hosts(link: str, servers: object) -> list[str]:
    """Return unique store hosts from `link` plus the file's `servers` list.

    Names that are not a plain lowercase DNS label are dropped, so a hostile
    metadata value can never steer the probe off `*.gofile.io`.
    """
    hosts: list[str] = []
    seen: set[str] = set()

    def add(host: Optional[str]) -> None:
        if host and host not in seen:
            seen.add(host)
            hosts.append(host)

    link_host = urlsplit(link).hostname
    add(link_host)
    if isinstance(servers, (list, tuple)):
        for name in servers:
            if isinstance(name, str) and _STORE_LABEL.match(name):
                add(f"{name}.gofile.io")
    return hosts


def pick_fastest_host(
    link: str,
    servers: object,
    *,
    end: float,
    session: Callable[[], requests.Session],
    remaining: Callable[[float], float],
    fetch: Optional[Callable[[str, float], Optional[float]]] = None,
) -> Optional[str]:
    """Probe candidates and return the lowest-latency host, or None to keep the link.

    `fetch(host, timeout)` returns the RTT in seconds or None on failure; tests
    inject a fake, production uses `_https_rtt`. Every failure path degrades to
    None so an unreachable probe fleet never blocks the transfer.
    """
    hosts = candidate_hosts(link, servers)
    if len(hosts) < 2:
        return None  # nothing to choose between
    if fetch is None:
        fetch = _https_rtt(session=session, remaining=remaining, end=end)
    results: list[tuple[float, str]] = []
    for host in hosts:
        try:
            rtt = fetch(host, _PROBE_TIMEOUT_S)
        except Exception:
            rtt = None
        if rtt is not None:
            results.append((rtt, host))
    if not results:
        return None
    results.sort()
    fastest = results[0][1]
    original = urlsplit(link).hostname
    return fastest if fastest != original else None


def _https_rtt(
    *,
    session: Callable[[], requests.Session],
    remaining: Callable[[float], float],
    end: float,
) -> Callable[[str, float], Optional[float]]:
    """Build an unauthenticated HTTPS time-to-response-headers probe."""

    def fetch(host: str, timeout: float) -> Optional[float]:
        budget = min(timeout, max(0.0, remaining(end)))
        if budget <= 0:
            return None
        started = time.monotonic()
        with session() as s:
            # Redirects are never followed: a 30x could send the probe (and any
            # cookies/headers) outside the `*.gofile.io` host allowlist, so a
            # redirecting store simply counts as unreachable here.
            response = s.get(f"https://{host}/", timeout=budget, stream=True, allow_redirects=False)
            with response:
                return time.monotonic() - started

    return fetch


def rewrite_link_host(link: str, host: str) -> str:
    """Return `link` with its host replaced by `host`, keeping path and query."""
    parts = urlsplit(link)
    if not host or not _STORE_LABEL.match(host.split(".", 1)[0]) or "." not in host:
        raise GofileError("SCHEMA_ERROR", "Invalid region host")
    if not host.endswith(".gofile.io"):
        raise GofileError("SCHEMA_ERROR", "Region host must be under gofile.io")
    return urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))
