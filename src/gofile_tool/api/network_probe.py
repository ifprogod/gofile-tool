"""Probe fixed Gofile HTTPS endpoints without authentication when explicitly requested."""

import time
from typing import Protocol

import requests

from gofile_tool.api.transport import network_failure_message
from gofile_tool.errors import GofileError

# Use a fixed allowlist to prevent SSRF; never transmit account credentials.
_ENDPOINTS = (
    ("website", "https://gofile.io/"),
    ("api", "https://api.gofile.io/"),
    ("upload", "https://upload.gofile.io/"),
)


class _ProbeClient(Protocol):
    deadline: float

    def session(self) -> requests.Session:
        """Return the requests session used for the probe."""
        ...

    def remaining(self, end: float) -> float:
        """Return the seconds left before the deadline `end`."""
        ...


class _NoAuth(requests.auth.AuthBase):
    """Suppress Requests' automatic .netrc credentials without disabling proxy env."""

    def __call__(self, request: requests.PreparedRequest) -> requests.PreparedRequest:
        return request


def probe_endpoints(client: _ProbeClient) -> list[dict[str, object]]:
    """Report endpoint reachability; account permissions and download availability are not probed.

    The API and transfer Session/proxy policy is used. No credentials are sent, redirects are not
    followed, requests are not retried, and no guest account is created.
    """
    end = time.monotonic() + client.deadline
    checks: list[dict[str, object]] = []
    for name, url in _ENDPOINTS:
        try:
            with (
                client.session() as session,
                session.request(
                    "HEAD",
                    url,
                    auth=_NoAuth(),
                    timeout=client.remaining(end),
                    allow_redirects=False,
                ) as response,
            ):
                checks.append(
                    {"endpoint": name, "reachable": True, "http_status": response.status_code}
                )
        except requests.RequestException as exc:
            checks.append(
                {
                    "endpoint": name,
                    "reachable": False,
                    "http_status": None,
                    "error": network_failure_message(exc).replace("API network", "Network", 1),
                }
            )
        except GofileError as exc:
            if exc.code != "DEADLINE":
                raise
            checks.append(
                {
                    "endpoint": name,
                    "reachable": False,
                    "http_status": None,
                    "error": "Deadline exceeded",
                }
            )
            break
    return checks
