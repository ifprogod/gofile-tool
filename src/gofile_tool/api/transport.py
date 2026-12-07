"""Apply exclusive proxy, bounded retry, and structured-failure policies to HTTP requests."""

import logging
import os
import secrets
import threading
import time
from typing import Any, Callable, Iterable, Optional, Protocol, cast
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter

from gofile_tool.authentication.provider import (
    AUTH_MODES,
    LANG,
    UA,
    BrowserTokenProvider,
    build_token_provider,
)
from gofile_tool.authentication.token_pool import TokenPool
from gofile_tool.errors import GofileError
from gofile_tool.transfers.upload_regions import UPLOAD_REGIONS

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


API = "https://api.gofile.io"

# Never echo server-controlled text, even when it resembles an error code. Expose only fixed
# labels understood by this client.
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
    }
)


def network_failure_message(exc: requests.RequestException) -> str:
    """Report a safe failure category without leaking URLs, tokens or proxy credentials.

    These are exception classes, not root-cause claims; for example, a
    ConnectionError can mean DNS, firewall, routing or a remote reset.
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
    def get(self, token: str, timeout: float = 45) -> str: ...


class _CancelSignal(Protocol):
    def is_set(self) -> bool: ...


def decode_response(r: Any) -> dict[str, Any]:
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
    code = "API_ERROR"
    retryable = False
    if status in ("error-owner", "error-notOwner", "error-limits"):
        code = "ACCESS_DENIED"
    elif r.status_code == 429 or status == "error-rateLimit":
        code, retryable = "RATE_LIMIT", True
    elif r.status_code >= 500:
        code, retryable = "NETWORK_ERROR", True
    elif status == "error-notPremium":
        if r.status_code in (401, 403):
            # Account for the live service's generic 401, which it has returned even for invalid
            # content codes. Do not claim that the account tier is certainly the cause or imply
            # that the content exists.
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
    # Do not echo response body: gateways/API messages may contain credentials.
    status_clause = (
        f"status {status}" if status else ("non-JSON" if j is None else "unrecognized status")
    )
    hint = ""
    if status == "error-notPremium" and r.status_code in (401, 403):
        hint = (
            "; access was denied. Check the account token, permissions, and content ID. "
            "This response does not confirm whether the content ID exists or identify the exact cause"
        )
    elif status == "error-notPremium":
        hint = "; the service reports an account-tier restriction for this operation"
    raise GofileError(
        code,
        f"Gofile request failed (HTTP {r.status_code}, {status_clause}){hint}",
        retryable=retryable,
        http_status=r.status_code,
        api_status=status,
    )


class Transport:
    def __init__(
        self,
        token: Optional[str] = None,
        use_tor: bool = False,
        verbose: bool = False,
        proxy: Optional[str] = None,
        timeout: float = 30,
        retries: int = 2,
        deadline: float = 300,
        provider: Optional[_TokenProvider] = None,
        auth_mode: str = "auto",
        browser_sandbox: bool = True,
        token_callback: Optional[Callable[[str], None]] = None,
        limit_rate: float = 0,
        cancel_event: Optional[_CancelSignal] = None,
        upload_region: str = "auto",
        token_pool: Optional[Iterable[str]] = None,
        progress_callback: Optional[Callable[[int, int], None]] = None,
        adaptive_rate: bool = False,
        keyring_account: Optional[str] = None,
        retry_guest: bool = False,
        strict_names: bool = False,
    ) -> None:
        if not isinstance(upload_region, str) or upload_region not in UPLOAD_REGIONS:
            raise GofileError("INVALID_INPUT", "Unknown upload region")
        self.upload_region = upload_region
        if use_tor:
            raise GofileError(
                "INVALID_INPUT",
                "Automatic Tor management was removed. Supply an explicit --proxy instead.",
            )
        import math

        if (
            not isinstance(timeout, (int, float))
            or not isinstance(deadline, (int, float))
            or isinstance(timeout, bool)
            or isinstance(deadline, bool)
        ):
            raise GofileError("INVALID_INPUT", "Timeout and deadline must be numeric")
        if not isinstance(retries, int) or isinstance(retries, bool):
            raise GofileError("INVALID_INPUT", "retries must be an integer")
        try:
            finite = math.isfinite(timeout) and math.isfinite(deadline)
        except OverflowError:
            finite = False
        if not finite:
            raise GofileError("INVALID_INPUT", "Timeout and deadline must be finite")
        if timeout <= 0 or deadline <= 0 or not 0 <= retries <= 100:
            raise GofileError(
                "INVALID_INPUT", "Timeout/deadline must be positive; retries must be 0..100"
            )
        if auth_mode not in AUTH_MODES:
            raise GofileError("INVALID_INPUT", "auth_mode must be browser, quickjs, auto or api")
        self.token_pool: Optional[TokenPool] = (
            token_pool
            if isinstance(token_pool, TokenPool)
            else (TokenPool(token_pool) if token_pool is not None else None)
        )
        self.token = (
            token
            or (self.token_pool.current() if self.token_pool is not None else None)
            or os.environ.get("GOFILE_TOKEN")
        )
        if not self.token and keyring_account:
            from gofile_tool.authentication.keyring_store import get_keyring_secret

            spec = keyring_account if ":" in keyring_account else f"gofile-tool:{keyring_account}"
            self.token = get_keyring_secret(spec)
        self.proxy = proxy or os.environ.get("GOFILE_PROXY")
        if self.proxy:
            try:
                u = urlsplit(self.proxy)
                port = u.port
            except ValueError:
                raise GofileError("INVALID_INPUT", "Malformed proxy URL") from None
            if u.scheme not in ("http", "https", "socks5", "socks5h") or not u.hostname or not port:
                raise GofileError(
                    "INVALID_INPUT", "Invalid proxy URL; explicit host and port are required"
                )
        self.timeout, self.retries, self.deadline = timeout, retries, deadline
        self.retry_guest = bool(retry_guest)
        self.strict_names = bool(strict_names)
        self.warnings: list[str] = []
        self.auth_mode = auth_mode
        self.provider = (
            provider
            if provider is not None
            else (
                BrowserTokenProvider(self.proxy, sandbox=browser_sandbox)
                if auth_mode == "browser"
                else build_token_provider(auth_mode, self.proxy, sandbox=browser_sandbox)
            )
        )
        self.token_callback = token_callback
        self.root: Any = None
        self._resolved_upload_url: Optional[str] = None
        self._session_lock = threading.Lock()
        self._pooled_session: Optional[requests.Session] = None
        self.verbose = verbose
        self.cancel_event = cancel_event
        from gofile_tool.transfers.aimd import AIMDController
        from gofile_tool.transfers.limiter import BandwidthLimiter

        self.limiter = BandwidthLimiter(limit_rate, progress_callback=progress_callback)
        self.aimd: Optional[AIMDController] = AIMDController() if adaptive_rate else None
        self.transfer_aimd: Optional[AIMDController] = None

    def transfer_window(self, concurrency: int) -> Any:
        """Return the AIMD window that gates transfer threads (created on first use).

        The window starts at the requested concurrency, so adaptive pacing never
        slows a healthy transfer; it only shrinks after 429/timeouts and recovers
        additively.  The first caller fixes the bound for this client.
        """
        from gofile_tool.transfers.aimd import AIMDController

        if self.aimd is None:
            return None
        if self.transfer_aimd is None:
            bound = max(1, min(int(concurrency), 1024))
            self.transfer_aimd = AIMDController(initial=bound, min_window=1, max_window=bound)
        return self.transfer_aimd

    def _build_raw_session(self) -> Any:
        s = requests.Session()
        if isinstance(s, _REAL_REQUESTS_SESSION):
            adapter = HTTPAdapter(pool_connections=64, pool_maxsize=1024)
            s.mount("https://", adapter)
            s.mount("http://", adapter)
        if self.proxy:
            s.trust_env = False
            s.proxies = {"http": self.proxy, "https": self.proxy}
        s.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
        return s

    def close(self) -> None:
        """Close pooled HTTP sockets and transient state cleanly."""
        self._resolved_upload_url = None
        with self._session_lock:
            if self._pooled_session is not None:
                self._pooled_session.close()
                self._pooled_session = None

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def session(self) -> Any:
        # Respect test doubles when `requests.Session` is monkeypatched.
        if requests.Session is not _REAL_REQUESTS_SESSION:
            return self._build_raw_session()
        with self._session_lock:
            if self._pooled_session is None:
                self._pooled_session = self._build_raw_session()
            return _SessionLease(self._pooled_session)

    def rotate_token(self) -> bool:
        """Advance to the next token in `token_pool` when rate-limited."""
        if self.token_pool is None or len(self.token_pool) <= 1:
            return False
        prev = self.token
        nxt = self.token_pool.rotate(prev)
        if nxt == prev:
            return False
        self.token = nxt
        return True

    def remaining(self, end: float) -> float:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise GofileError("CANCELLED", "Transfer cancelled")
        left = end - time.monotonic()
        if left <= 0:
            raise GofileError("DEADLINE", "Operation deadline exceeded", retryable=True)
        return min(self.timeout, left)

    def pause(self, attempt: int, end: float, retry_after: Optional[str] = None) -> None:
        # Match random.random()'s [0, 1) jitter range and 53-bit precision; use the OS CSPRNG
        # instead of process-global pseudorandom state.
        delay = min(30, 2**attempt + secrets.randbelow(2**53) / 2**53)
        if retry_after:
            try:
                delay = max(delay, max(0, float(retry_after)))
            except ValueError:
                from email.utils import parsedate_to_datetime

                try:
                    delay = max(delay, parsedate_to_datetime(retry_after).timestamp() - time.time())
                except (ValueError, TypeError, OverflowError):
                    logging.getLogger(__name__).warning(
                        "Ignoring malformed Retry-After header; using exponential backoff"
                    )
        if delay >= end - time.monotonic():
            raise GofileError("DEADLINE", "Retry wait exceeds operation deadline", retryable=True)
        time.sleep(delay)

    def request(
        self,
        method: str,
        path: str,
        *,
        end: Optional[float] = None,
        auth: bool = True,
        website: bool = False,
        **kw: Any,
    ) -> dict[str, Any]:
        end = end if end is not None else time.monotonic() + self.deadline
        self.remaining(end)
        if auth and not self.token:
            self.new_account(end=end)
        headers = dict(kw.pop("headers", {}))
        # Use account creation to establish the token for authenticated calls. Treat the cast as
        # static only; preserve existing dynamic SDK behavior.
        if auth:
            headers["Authorization"] = "Bearer " + cast(str, self.token)
        if website and self.auth_mode != "api":
            headers["X-Website-Token"] = self.provider.get(
                cast(str, self.token), timeout=self.remaining(end)
            )
            headers["X-BL"] = LANG
        # Assume guest account creation can commit before its response is lost. Never automatically
        # replay any mutation.
        account_creation = method.upper() == "POST" and path == "/accounts"
        replayable = method.upper() == "GET" or (account_creation and self.retry_guest)
        attempts = self.retries + 1 if replayable else 1
        with self.session() as session:
            attempt = 0
            while True:
                retry_after = None
                if self.aimd is not None:
                    self.aimd.acquire()
                try:
                    with session.request(
                        method,
                        API + path,
                        headers=headers,
                        timeout=self.remaining(end),
                        allow_redirects=False,
                        **kw,
                    ) as r:
                        retry_after = r.headers.get("Retry-After")
                        decoded = decode_response(r)
                    if self.aimd is not None:
                        self.aimd.release_success()
                    return decoded
                except requests.RequestException as exc:
                    if self.aimd is not None:
                        self.aimd.release_throttle()
                    error = GofileError(
                        "NETWORK_ERROR", network_failure_message(exc), retryable=True
                    )
                except GofileError as e:
                    if self.aimd is not None:
                        if e.code == "RATE_LIMIT":
                            self.aimd.release_throttle()
                        else:
                            self.aimd.release_success()
                    error = e
                if account_creation and error.retryable and attempt == attempts - 1:
                    replay_note = (
                        f"{attempt + 1} attempt(s) were made; one or more guest accounts "
                        "may have been created."
                        if self.retry_guest
                        else "No automatic replay was attempted."
                    )
                    raise GofileError(
                        error.code,
                        "Guest account creation failed; an account may have been created. "
                        + replay_note,
                        retryable=False,
                        http_status=error.http_status,
                        api_status=error.api_status,
                    ) from None
                if not error.retryable or attempt == attempts - 1:
                    raise error
                if error.code == "RATE_LIMIT" and auth and self.rotate_token():
                    headers["Authorization"] = "Bearer " + cast(str, self.token)
                    if website and self.auth_mode != "api":
                        headers["X-Website-Token"] = self.provider.get(
                            cast(str, self.token), timeout=self.remaining(end)
                        )
                self.pause(attempt, end, retry_after)
                attempt += 1

    def new_account(self, *, end: Optional[float] = None) -> bool:
        j = self.request("POST", "/accounts", auth=False, end=end)
        d = j.get("data") or {}
        if not isinstance(d, dict) or not isinstance(d.get("token"), str) or not d["token"]:
            raise GofileError(
                "SCHEMA_ERROR",
                "Guest response has no account token; an account may have been created",
            )
        self.token, self.root = d["token"], d.get("rootFolder")
        if self.token_callback:
            self.token_callback(cast(str, self.token))
        return True
