"""Transport construction policy: option validation and credential/proxy resolution."""

import math
import os
import ssl
from pathlib import Path
from typing import Optional, Union, cast
from urllib.parse import urlsplit, urlunsplit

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
    """Return a forward-proxy URL with an explicit supported scheme, host, and port."""
    if proxy is None or proxy == "":
        return None
    if not isinstance(proxy, str):
        raise GofileError("INVALID_INPUT", "Proxy URL must be a string")
    try:
        u = urlsplit(proxy)
        port = u.port
    except ValueError:
        raise GofileError("INVALID_INPUT", "Malformed proxy URL") from None
    if (
        u.scheme not in ("http", "https", "socks5", "socks5h")
        or not u.hostname
        or not port
        or u.path not in ("", "/")
        or u.query
        or u.fragment
    ):
        raise GofileError(
            "INVALID_INPUT",
            "Proxy URL requires http, https, socks5, or socks5h with an explicit host and port",
        )
    return proxy


def validated_proxy_prefix(prefix: Optional[str]) -> Optional[str]:
    """Validate an HTTPS reverse-proxy prefix that forwards absolute Gofile URLs in its path."""
    if prefix is None or prefix == "":
        return None
    if not isinstance(prefix, str):
        raise GofileError("INVALID_INPUT", "Proxy prefix must be a string")
    try:
        u = urlsplit(prefix)
        _ = u.port
    except ValueError:
        raise GofileError("INVALID_INPUT", "Malformed proxy-prefix URL") from None
    if (
        u.scheme != "https"
        or not u.hostname
        or u.username is not None
        or u.password is not None
        or u.query
        or u.fragment
        or "\\" in u.path
        or ".." in u.path.split("/")
    ):
        raise GofileError(
            "INVALID_INPUT",
            "Proxy prefix must be an HTTPS URL without credentials, query, or fragment",
        )
    path = u.path or "/"
    if not path.endswith("/"):
        path += "/"
    return urlunsplit((u.scheme, u.netloc, path, "", ""))


def validated_ca_bundle(
    ca_bundle: Optional[Union[str, os.PathLike[str]]],
) -> Optional[str]:
    """Validate an explicit PEM CA-bundle path without disabling certificate verification."""
    if ca_bundle is None:
        return None
    try:
        path = Path(ca_bundle).expanduser().resolve(strict=True)
        if not path.is_file():
            raise OSError("not a regular file")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=str(path))
        if not context.get_ca_certs():
            raise OSError("bundle contains no CA certificates")
    except (OSError, ssl.SSLError, TypeError, ValueError):
        raise GofileError(
            "INVALID_INPUT", "CA bundle must be a readable PEM file containing CA certificates"
        ) from None
    return str(path)


def build_provider(
    provider: Optional[_TokenProvider],
    auth_mode: str,
    proxy: Optional[str],
    sandbox: bool,
    proxy_prefix: Optional[str] = None,
    ca_bundle: Optional[str] = None,
) -> _TokenProvider:
    """Use the injected token provider, or build the one `auth_mode` selects."""
    if provider is not None:
        return provider
    # `build_token_provider` maps every mode, including `browser`, onto its provider.
    built = build_token_provider(
        auth_mode, proxy, sandbox=sandbox, proxy_prefix=proxy_prefix, ca_bundle=ca_bundle
    )
    return cast(_TokenProvider, built)
