"""Transport construction policy: option validation and credential/proxy resolution."""

import math
import os
from typing import Optional, cast
from urllib.parse import urlsplit

from gofile_tool.authentication.provider import AUTH_MODES, build_token_provider
from gofile_tool.authentication.token_pool import TokenPool
from gofile_tool.errors import GofileError
from gofile_tool.transfers.upload_regions import UPLOAD_REGIONS

from .response import _TokenProvider


def validate_transport_options(
    *,
    upload_region: str,
    use_tor: bool,
    timeout: float,
    deadline: float,
    retries: int,
    auth_mode: str,
) -> None:
    """Reject unusable transport options before any session or credential is touched."""
    if not isinstance(upload_region, str) or upload_region not in UPLOAD_REGIONS:
        raise GofileError("INVALID_INPUT", "Unknown upload region")
    if use_tor:
        raise GofileError(
            "INVALID_INPUT",
            "Automatic Tor management was removed. Supply an explicit --proxy instead.",
        )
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


def resolve_token(
    token: Optional[str], token_pool: Optional[TokenPool], keyring_account: Optional[str]
) -> Optional[str]:
    """Pick the initial token: explicit, pool, environment, then keyring."""
    resolved = (
        token
        or (token_pool.current() if token_pool is not None else None)
        or os.environ.get("GOFILE_TOKEN")
    )
    if not resolved and keyring_account:
        from gofile_tool.authentication.keyring_store import get_keyring_secret

        spec = keyring_account if ":" in keyring_account else f"gofile-tool:{keyring_account}"
        resolved = get_keyring_secret(spec)
    return resolved


def validated_proxy(proxy: Optional[str]) -> Optional[str]:
    """Return the proxy URL only when it names an explicit scheme, host, and port."""
    if not proxy:
        return None
    try:
        u = urlsplit(proxy)
        port = u.port
    except ValueError:
        raise GofileError("INVALID_INPUT", "Malformed proxy URL") from None
    if u.scheme not in ("http", "https", "socks5", "socks5h") or not u.hostname or not port:
        raise GofileError("INVALID_INPUT", "Invalid proxy URL; explicit host and port are required")
    return proxy


def build_provider(
    provider: Optional[_TokenProvider], auth_mode: str, proxy: Optional[str], sandbox: bool
) -> _TokenProvider:
    """Use the injected token provider, or build the one `auth_mode` selects."""
    if provider is not None:
        return provider
    # `build_token_provider` maps every mode, including `browser`, onto its provider.
    built = build_token_provider(auth_mode, proxy, sandbox=sandbox)
    return cast(_TokenProvider, built)
