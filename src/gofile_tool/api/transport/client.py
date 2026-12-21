"""HTTP transport: pooled sessions, bounded retry, and guest-account bootstrap."""

import logging
import os
import secrets
import threading
import time
from collections.abc import Iterable
from typing import Any, Callable, Optional, Union, cast

import requests
from requests.adapters import HTTPAdapter

from gofile_tool.authentication.provider import LANG, UA
from gofile_tool.authentication.token_pool import TokenPool
from gofile_tool.errors import GofileError

from .config import (
    build_provider,
    resolve_token,
    validate_transport_options,
    validated_ca_bundle,
    validated_proxy,
    validated_proxy_prefix,
)
from .response import (
    _REAL_REQUESTS_SESSION,
    _CancelSignal,
    _SessionLease,
    _TokenProvider,
    decode_response,
    network_failure_message,
)


def _api_base() -> str:
    """Return the API base URL from the package, where it stays overridable."""
    from gofile_tool.api.transport import API

    return API


# A website token rejected with one of these statuses usually means the 4-hour window the
# client signed differs from the server's (clock skew or an in-flight boundary crossing),
# not a wrong account token; the transport retries adjacent windows before failing.
_TOKEN_WINDOW_STATUSES = frozenset({"error-notPremium", "error-token", "error-wrongToken"})


def _prepare_request_headers(
    client: Any,
    method: str,
    path: str,
    auth: bool,
    website: bool,
    kw: dict[str, Any],
    end: float,
) -> dict[str, str]:
    """Build request headers, establishing or rotating credentials as required."""
    if auth and not client.token:
        client.new_account(end=end)
    headers = dict(kw.pop("headers", {}))
    # Use account creation to establish the token for authenticated calls; the cast is static
    # only.
    if auth:
        headers["Authorization"] = "Bearer " + cast(str, client.token)
    if website and client.auth_mode != "api":
        headers["X-Website-Token"] = client.provider.get(
            cast(str, client.token), timeout=client.remaining(end)
        )
        headers["X-BL"] = LANG
    return headers


def _replay_policy(
    method: str, path: str, kw: dict[str, Any], retry_guest: bool, retries: int
) -> tuple[bool, bool, int]:
    """Return `(account_creation, guest_creation, attempts)` for one request.

    Assume account creation can commit before its response is lost. Only anonymous guest
    creation may opt into retry; replaying an email registration could send duplicate links.
    """
    account_creation = method.upper() == "POST" and path == "/accounts"
    guest_creation = account_creation and not kw.get("json")
    replayable = method.upper() == "GET" or (guest_creation and retry_guest)
    attempts = retries + 1 if replayable else 1
    return account_creation, guest_creation, attempts


def _account_creation_failure_message(guest_creation: bool, retry_guest: bool, attempt: int) -> str:
    """Build the non-retryable account-creation failure message."""
    if guest_creation:
        replay_note = (
            f"{attempt + 1} attempt(s) were made; one or more guest accounts may have been created."
            if retry_guest
            else "No automatic replay was attempted."
        )
        return "Guest account creation failed; an account may have been created. " + replay_note
    return (
        "Account registration failed; a sign-in email may already have been "
        "sent. No automatic replay was attempted."
    )


class _PrefixRoutingSession(requests.Session):
    """Route every absolute Gofile HTTP request through an HTTPS URL-prefix proxy."""

    def __init__(self, prefix: str) -> None:
        super().__init__()
        self._prefix = prefix

    def send(self, request: requests.PreparedRequest, **kwargs: Any) -> requests.Response:
        """Rewrite only the prepared destination URL; keep the original path in the proxy URL."""
        url = request.url
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            if not url.startswith(self._prefix):
                request.url = self._prefix + url
        return super().send(request, **kwargs)


class Transport:
    """Authenticated Gofile API transport with pooled sessions, deadlines, and retries."""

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
        max_rps: float = 0,
        *,
        proxy_prefix: Optional[str] = None,
        ca_bundle: Optional[Union[str, os.PathLike[str]]] = None,
    ) -> None:
        validate_transport_options(
            upload_region=upload_region,
            use_tor=use_tor,
            timeout=timeout,
            deadline=deadline,
            retries=retries,
            auth_mode=auth_mode,
        )
        self.upload_region = upload_region
        self.token_pool: Optional[TokenPool] = (
            token_pool
            if isinstance(token_pool, TokenPool)
            else (TokenPool(token_pool) if token_pool is not None else None)
        )
        self.token = resolve_token(token, self.token_pool, keyring_account)
        self.proxy = validated_proxy(proxy or os.environ.get("GOFILE_PROXY"))
        self.proxy_prefix = validated_proxy_prefix(
            proxy_prefix or os.environ.get("GOFILE_PROXY_PREFIX")
        )
        environment_ca = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE")
        self.ca_bundle = validated_ca_bundle(ca_bundle if ca_bundle is not None else environment_ca)
        self.timeout, self.retries, self.deadline = timeout, retries, deadline
        self.retry_guest = bool(retry_guest)
        self.strict_names = bool(strict_names)
        self.warnings: list[str] = []
        self.auth_mode = auth_mode
        self.provider = build_provider(
            provider,
            auth_mode,
            self.proxy,
            browser_sandbox,
            proxy_prefix=self.proxy_prefix,
            ca_bundle=self.ca_bundle,
        )
        self.token_callback = token_callback
        self.root: Any = None
        self._resolved_upload_url: Optional[str] = None
        self._session_lock = threading.Lock()
        self._pooled_session: Optional[requests.Session] = None
        self.verbose = verbose
        self.cancel_event = cancel_event
        from gofile_tool.transfers.aimd import AIMDController
        from gofile_tool.transfers.limiter import BandwidthLimiter, RequestLimiter

        self.limiter = BandwidthLimiter(limit_rate, progress_callback=progress_callback)
        self.request_limiter: Optional[RequestLimiter] = (
            RequestLimiter(max_rps) if max_rps else None
        )
        self.aimd: Optional[AIMDController] = AIMDController() if adaptive_rate else None
        self.transfer_aimd: Optional[AIMDController] = None
        self._transfer_lock = threading.Lock()

    def start_transfer(self) -> None:
        """Forget the pacing window of the previous transfer.

        A window is sized for one transfer's concurrency and may have been shrunk by its 429s and
        timeouts; the next transfer must start at its own full concurrency, not inherit either.
        """
        with self._transfer_lock:
            self.transfer_aimd = None

    def transfer_window(self, concurrency: int) -> Any:
        """Return the AIMD window that gates the current transfer's threads, creating it on first use.

        The window starts at the requested concurrency and only shrinks after 429s and timeouts, so
        it never slows a healthy transfer. The first caller after `start_transfer` fixes the bound;
        inner units of the same transfer (single segments, whole files) reuse the window whatever
        their own concurrency.
        """
        from gofile_tool.transfers.aimd import AIMDController

        if self.aimd is None:
            return None
        with self._transfer_lock:
            if self.transfer_aimd is None:
                bound = max(1, min(int(concurrency), 1024))
                self.transfer_aimd = AIMDController(initial=bound, min_window=1, max_window=bound)
            return self.transfer_aimd

    def _build_raw_session(self) -> Any:
        s = _PrefixRoutingSession(self.proxy_prefix) if self.proxy_prefix else requests.Session()
        if isinstance(s, _REAL_REQUESTS_SESSION):
            adapter = HTTPAdapter(pool_connections=64, pool_maxsize=1024)
            s.mount("https://", adapter)
            s.mount("http://", adapter)
        if self.proxy or self.proxy_prefix:
            s.trust_env = False
        if self.proxy:
            s.proxies = {"http": self.proxy, "https": self.proxy}
        if self.ca_bundle:
            s.verify = self.ca_bundle
        s.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
        return s

    def close(self) -> None:
        """Close pooled HTTP sockets and transient state."""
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
        """Return a session for one request; real clients share one pooled session."""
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
        """Return the next request timeout, or raise on cancellation or an expired deadline."""
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise GofileError("CANCELLED", "Transfer cancelled")
        left = end - time.monotonic()
        if left <= 0:
            raise GofileError("DEADLINE", "Operation deadline exceeded", retryable=True)
        return min(self.timeout, left)

    def pause(self, attempt: int, end: float, retry_after: Optional[str] = None) -> None:
        """Wait out exponential backoff with jitter, honoring `Retry-After` and the deadline."""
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
        """Send one API request, retrying only replayable calls, and return the decoded payload."""
        end = end if end is not None else time.monotonic() + self.deadline
        self.remaining(end)
        headers = _prepare_request_headers(self, method, path, auth, website, kw, end)
        account_creation, guest_creation, attempts = _replay_policy(
            method, path, kw, self.retry_guest, self.retries
        )
        with self.session() as session:
            attempt = 0
            window_offsets = [-1, 1]
            while True:
                retry_after = None
                # Pace first, then borrow an AIMD slot: a pacing wait that raises
                # (cancel/deadline) must not leak an acquired AIMD slot.
                if self.request_limiter is not None:
                    self.request_limiter.acquire(end, self.cancel_event)
                if self.aimd is not None:
                    self.aimd.acquire()
                try:
                    with session.request(
                        method,
                        _api_base() + path,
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
                if (
                    website
                    and self.auth_mode != "api"
                    and error.http_status in (401, 403)
                    and error.api_status in _TOKEN_WINDOW_STATUSES
                    and window_offsets
                ):
                    # Resend once per adjacent 4-hour window with a freshly generated token
                    # before treating the rejection as final; the rejected request did not
                    # commit, so replaying it is safe even for mutations.
                    self.provider.invalidate()
                    headers["X-Website-Token"] = self.provider.get(
                        cast(str, self.token),
                        timeout=self.remaining(end),
                        window_offset=window_offsets.pop(0),
                    )
                    continue
                if account_creation and error.retryable and attempt == attempts - 1:
                    message = _account_creation_failure_message(
                        guest_creation, self.retry_guest, attempt
                    )
                    raise GofileError(
                        error.code,
                        message,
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
        """Create a guest account and store its token and root folder."""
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
