"""Response decoding and the fixed labels the transport may expose."""

from typing import Any, Optional, Protocol, cast

import requests

from gofile_tool.errors import GofileError

_REAL_REQUESTS_SESSION = requests.Session


class _SessionLease:
    """Context-manager lease around a persistent pooled `requests.Session`."""

    def __init__(self, underlying: requests.Session) -> None:
        self._session = underlying

    def __enter__(self) -> requests.Session:
        return self._session

    def __exit__(self, *args: object) -> None:
        return None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._session, name)


# Expose only the fixed status labels; server-controlled text is not echoed, even when it resembles
# an error code.
_SAFE_API_STATUSES = frozenset(
    {
        "ok",
        "error-rateLimit",
        "error-notPremium",
        "error-token",
        "error-wrongToken",
        "error-accountId",
        "error-notFound",
        "error-notOwner",
        "error-owner",
        "error-limits",
        "error-field",
        "error-contentsId",
        "error-tags",
        "error-rootFolder",
        "error-protectedFolder",
    }
)


def network_failure_message(exc: requests.RequestException) -> str:
    """Describe a request failure by exception class.

    URLs, tokens, and proxy credentials are not exposed. The class is not a root-cause claim: a
    `ConnectionError` can mean DNS, firewall, routing, or a remote reset.
    """
    if isinstance(exc, requests.exceptions.ProxyError):
        return "API network request failed (proxy connection error); check the proxy and its route"
    if isinstance(exc, requests.exceptions.SSLError):
        return "API network request failed (TLS error); check certificates and TLS interception"
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return "API network request failed (connection timeout); check DNS, routing and firewall"
    if isinstance(exc, requests.exceptions.ReadTimeout):
        return "API network request failed (read timeout); check the connection and timeout"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "API network request failed (connection error); check DNS, routing and firewall"
    if isinstance(exc, requests.exceptions.Timeout):
        return "API network request failed (timeout); check the connection and timeout"
    return "API network request failed (request error)"


class _TokenProvider(Protocol):
    def get(self, token: str, timeout: float = 45, window_offset: int = 0) -> str:
        """Return the website token for the account `token`, shifted by `window_offset`
        four-hour windows when the caller is retrying a boundary mismatch."""
        ...

    def invalidate(self) -> None:
        """Drop the cached website token so the next call regenerates it."""
        ...


class _CancelSignal(Protocol):
    def is_set(self) -> bool:
        """Report whether cancellation has been requested."""
        ...


def _map_error_code(r: Any, status: Optional[str], j: Any) -> tuple[str, bool]:
    """Map an HTTP status + API status string to `(code, retryable)`."""
    code = "API_ERROR"
    retryable = False
    if status in (
        "error-owner",
        "error-notOwner",
        "error-limits",
        "error-rootFolder",
        "error-protectedFolder",
    ):
        code = "ACCESS_DENIED"
    elif status in ("error-field", "error-contentsId", "error-tags"):
        code = "INVALID_INPUT"
    elif r.status_code == 429 or status == "error-rateLimit":
        code, retryable = "RATE_LIMIT", True
    elif r.status_code >= 500:
        code, retryable = "NETWORK_ERROR", True
    elif status == "error-notPremium":
        if r.status_code in (401, 403):
            # The service returns a generic 401 even for invalid content codes, so the message names
            # no cause and does not confirm that the content exists.
            code = "ACCESS_DENIED"
        else:
            code = "PREMIUM_REQUIRED"
    elif r.status_code in (401, 403) or status in (
        "error-token",
        "error-wrongToken",
        "error-accountId",
    ):
        code = "ACCESS_DENIED"
    elif r.status_code == 404 or status == "error-notFound":
        code = "NOT_FOUND"
    elif j is None:
        code = "SCHEMA_ERROR"
    return code, retryable


def _error_hint(r: Any, status: Optional[str]) -> str:
    """Return the non-sensitive hint suffix: manual fallback, tier, and quota denials.

    Every hint names a concrete next step; none echo the response body, because gateways and
    the API itself may put credentials in an error message.
    """
    if status == "error-notPremium" and r.status_code in (401, 403):
        return (
            "; access was denied. Check the account token, permissions, and content ID. "
            "This response does not confirm whether the content ID exists or identify the exact cause"
            ". API listings, search, copy, move, import, and direct links are Premium-only"
            " — `gft account` shows the token's tier"
        )
    if status == "error-notPremium":
        return "; the service reports an account-tier restriction for this operation"
    if status == "error-limits":
        return (
            "; account quota exceeded (storage or content count; free accounts cap at "
            "10,000 stored contents) — see `gft quota`"
        )
    if status == "error-notFound" or (status is None and r.status_code == 404):
        return (
            "; the service has nothing at that ID. The same answer covers a mistyped or deleted "
            "ID and a folder the expiry policy already emptied — open https://gofile.io/d/CONTENT_ID "
            "to check it by hand, and `gft tree --json` to see what the current token can still reach"
        )
    if status in ("error-field", "error-contentsId", "error-tags"):
        return (
            "; the service rejected a value in the request. Compare the payload with `gft schema`, "
            "and fall back to https://gofile.io to perform this one operation in the web UI while "
            "the accepted values are unclear"
        )
    return ""


def decode_response(r: Any) -> dict[str, Any]:
    """Decode one API response into a payload, or raise the mapped `GofileError`."""
    try:
        j = r.json()
    except (ValueError, requests.exceptions.JSONDecodeError):
        j = None
    status = j.get("status") if isinstance(j, dict) else None
    if not isinstance(status, str) or status not in _SAFE_API_STATUSES:
        status = None
    if 200 <= r.status_code < 300 and status == "ok":
        # Accept only statuses validated against the mapping above.
        return cast(dict[str, Any], j)
    code, retryable = _map_error_code(r, status, j)
    # Do not echo response body: gateways/API messages may contain credentials.
    status_clause = (
        f"status {status}" if status else ("non-JSON" if j is None else "unrecognized status")
    )
    raise GofileError(
        code,
        f"Gofile request failed (HTTP {r.status_code}, {status_clause}){_error_hint(r, status)}",
        retryable=retryable,
        http_status=r.status_code,
        api_status=status,
    )
