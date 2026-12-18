"""HMAC-SHA256 signed JSON webhook notifications for long-running GFT operations."""

import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Mapping
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

import requests

from gofile_tool import __version__
from gofile_tool.errors import GofileError

_SENSITIVE_KEYS = frozenset({"token", "password", "passphrase", "private_key", "secret"})
MAX_RETRY_DELAY = 30.0


def _redact_payload(obj: Any) -> Any:
    if isinstance(obj, Mapping):
        return {
            str(k): ("[REDACTED]" if str(k).lower() in _SENSITIVE_KEYS else _redact_payload(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_redact_payload(v) for v in obj]
    return obj


def validate_webhook_url(url: str) -> str:
    """Allow `https://` endpoints or loopback `http://127.0.0.1` / `http://localhost`."""
    parsed = urlsplit(url.strip())
    host = (parsed.hostname or "").lower()
    if parsed.username or parsed.password:
        raise GofileError("INVALID_INPUT", "Webhook URL must not embed credentials")
    if parsed.scheme == "https" and host:
        return url.strip()
    if parsed.scheme == "http" and host in ("127.0.0.1", "localhost", "::1"):
        return url.strip()
    raise GofileError(
        "INVALID_INPUT", "Webhook URL must use https:// (or http://127.0.0.1 for local receivers)"
    )


def _status_error(status: int) -> GofileError:
    """Classify a receiver status; only HTTP 429/5xx are worth another attempt."""
    message = f"Webhook endpoint returned HTTP {status}"
    if status == 429:
        return GofileError("RATE_LIMIT", message, retryable=True, http_status=status)
    if status >= 500:
        return GofileError("NETWORK_ERROR", message, retryable=True, http_status=status)
    if status in (401, 403):
        return GofileError("ACCESS_DENIED", message, http_status=status)
    return GofileError("API_ERROR", message, http_status=status)


def _retry_delay(attempt: int, retry_after: Optional[str]) -> float:
    """Exponential backoff, extended by a numeric `Retry-After` and capped."""
    delay = min(MAX_RETRY_DELAY, float(2**attempt))
    if retry_after:
        try:
            delay = max(delay, min(MAX_RETRY_DELAY, max(0.0, float(retry_after))))
        except ValueError:
            pass  # malformed Retry-After: keep the exponential backoff
    return delay


def send_webhook(
    url: str,
    event_type: str,
    payload: Mapping[str, Any],
    *,
    signing_key: Optional[str] = None,
    timeout: float = 10.0,
    session_factory: Optional[Callable[[], Any]] = None,
    retries: int = 2,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Deliver a redacted JSON event envelope with optional `X-Gft-Signature-256` HMAC header.

    Redirects are never followed: the signed body (and its signature) must not be
    replayed to whatever host a receiver names in `Location`. A transient failure
    (connection error, HTTP 429/5xx) is retried with the same `X-Gft-Delivery` id so
    receivers can deduplicate.
    """
    if type(retries) is not int or retries < 0:
        raise GofileError("INVALID_INPUT", "Webhook retries must be a non-negative integer")
    checked_url = validate_webhook_url(url)
    envelope = {
        "schema": "gft-webhook-v1",
        "event": event_type,
        "timestamp": int(time.time()),
        "data": _redact_payload(payload),
    }
    body = json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": f"gofile-tool-webhook/{__version__}",
        "X-Gft-Delivery": secrets.token_hex(16),
    }
    if signing_key:
        sig = hmac.new(signing_key.encode("utf-8"), body, hashlib.sha256).hexdigest()
        headers["X-Gft-Signature-256"] = f"sha256={sig}"

    factory = session_factory or requests.Session
    attempt = 0
    while True:
        retry_after: Optional[str] = None
        try:
            with factory() as s:
                with s.post(
                    checked_url,
                    data=body,
                    headers=headers,
                    timeout=timeout,
                    allow_redirects=False,
                ) as r:
                    status = int(r.status_code)
                    retry_after = r.headers.get("Retry-After")
        except requests.RequestException:
            error = GofileError("NETWORK_ERROR", "Webhook delivery request failed", retryable=True)
        else:
            if 200 <= status < 300:
                return {
                    "ok": True,
                    "status_code": status,
                    "signed": bool(signing_key),
                    "attempts": attempt + 1,
                }
            error = _status_error(status)
        if not error.retryable or attempt >= retries:
            raise error
        sleep(_retry_delay(attempt, retry_after))
        attempt += 1
