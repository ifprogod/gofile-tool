"""MCP launcher policy: host validation, bind preflight, and transport security."""

import argparse
import ipaddress
import os
import re
import socket
from typing import TYPE_CHECKING, Any, Optional, Protocol

from gofile_tool.authentication.token_file import read_token_file
from gofile_tool.errors import GofileError

if TYPE_CHECKING:  # pragma: no cover - import cycle free typing-only dependency
    from mcp.server.transport_security import TransportSecuritySettings


MIN_RESULT_BYTES = 1024


DEFAULT_HTTP_HOST = "127.0.0.1"


DEFAULT_HTTP_PORT = 8000


DEFAULT_HTTP_PATH = "/mcp"


DEFAULT_SSE_PATH = "/sse"


_SDK_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


_HOST_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")

# Credential-shaped fragments that must never reach stderr: a bearer header echoed by an
# exception, a `token=`/`password=` pair, or proxy userinfo. Ordinary prose such as
# "token file must not be a symlink" has no separator, so it survives unchanged.
_SECRET_TEXT = (
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer <redacted>"),
    (re.compile(r"(?i)\b(token|password|passphrase|secret)\s*[=:]\s*\S+"), r"\1=<redacted>"),
    (re.compile(r"://[^/\s:@]+:[^/\s@]+@"), "://<redacted>@"),
)


def redact(message: str) -> str:
    """Return `message` with credential-shaped fragments replaced by ``<redacted>``.

    Startup failures are printed so an operator can fix scopes, roots, or tokens, but
    the resolved secret must never be echoed: the policy layer is the only place that
    reads it, and the same text is what a bug report would paste.
    """
    for pattern, replacement in _SECRET_TEXT:
        message = pattern.sub(replacement, message)
    return message


# (flag, low, high, low_is_inclusive)
_BOUNDS: tuple[tuple[str, float, float, bool], ...] = (
    ("--max-plan-files", 1, 10_000_000, True),
    ("--max-file-bytes", 0, float("inf"), True),
    ("--download-workers", 1, 1024, True),
    ("--download-segments", 1, 128, True),
    ("--download-rate", 0, float("inf"), True),
    ("--request-timeout", 0, float("inf"), False),
    ("--operation-deadline", 0, float("inf"), False),
    ("--retries", 0, 100, True),
    ("--max-concurrent", 1, float("inf"), True),
    ("--max-result-bytes", MIN_RESULT_BYTES, float("inf"), True),
)


class _Server(Protocol):
    def run(self, *, transport: str, **kwargs: Any) -> None:
        """Serve the MCP application on the named transport."""
        ...


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _valid_host(host: str) -> bool:
    """Accept an IP literal or a syntactically valid hostname, nothing else.

    `host:port` forms, paths, and other mistakes are rejected here, so the operator gets a policy
    error instead of a silent failure inside the HTTP server.
    """
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    name = host[:-1] if host.endswith(".") else host
    if not name or len(name) > 253:
        return False
    labels = name.split(".")
    return all(_HOST_LABEL.fullmatch(label) for label in labels)


def _preflight_bind(host: str, port: int) -> Optional[str]:
    """Return an operator-facing reason when `host:port` cannot be bound, else `None`.

    The HTTP server logs nothing at the configured log level and exits with a bare status
    when it cannot resolve or bind, so both are checked here and reported as policy errors.
    """
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        return f"--host {host!r} cannot be resolved: {exc}"
    if not infos:
        return f"--host {host!r} cannot be resolved"
    failure: Optional[OSError] = None
    for family, socktype, proto, _canonical, address in infos:
        try:
            sock = socket.socket(family, socktype, proto)
        except OSError as exc:
            failure = exc
            continue
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6 and hasattr(socket, "IPV6_V6ONLY"):
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            sock.bind(address)
        except OSError as exc:
            failure = exc
        else:
            return None
        finally:
            sock.close()
    return f"cannot bind {host}:{port}: {failure}"


def _transport_security(host: str) -> Optional["TransportSecuritySettings"]:
    """DNS-rebinding protection (Host/Origin allowlist) for every loopback bind.

    The SDK enables it only for three literal loopback hosts, so the other addresses in 127.0.0.0/8
    are protected here as well. A non-loopback bind keeps the SDK default (no allowlist) because a
    reverse proxy or tunnel legitimately rewrites `Host`.
    """
    if not _is_loopback(host):
        return None
    from mcp.server.transport_security import TransportSecuritySettings

    allowed_hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    allowed_origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]
    if host not in _SDK_LOOPBACK_HOSTS:
        allowed_hosts += [host, f"{host}:*"]
        allowed_origins += [f"http://{host}", f"http://{host}:*"]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
    )


def _http_only_flags(args: argparse.Namespace) -> list[str]:
    """Return the HTTP-only flags the operator passed, so `stdio` can reject them by name."""
    given = [
        flag
        for flag, value in (
            ("--host", args.host),
            ("--port", args.port),
            ("--path", args.path),
            ("--http-token-file", args.http_token_file),
            ("--public-url", getattr(args, "public_url", None)),
        )
        if value is not None
    ]
    if getattr(args, "server_card", False):
        given.append("--server-card")
    return given


def _path_error(path: str) -> Optional[str]:
    """Reject paths an HTTP route cannot mount."""
    if not path.startswith("/") or len(path) > 256:
        return "--path must start with '/' and contain no query, fragment, or whitespace"
    if any(ch.isspace() or ch in "?#" for ch in path):
        return "--path must start with '/' and contain no query, fragment, or whitespace"
    return None


def _bind_policy(args: argparse.Namespace) -> tuple[Optional[str], tuple[str, int, str]]:
    """Validate `--host`, `--port`, and `--path`; return `(error, (host, port, path))`."""
    host = args.host if args.host is not None else DEFAULT_HTTP_HOST
    port = args.port if args.port is not None else DEFAULT_HTTP_PORT
    default_path = DEFAULT_HTTP_PATH if args.transport == "streamable-http" else DEFAULT_SSE_PATH
    path = args.path if args.path is not None else default_path
    policy = (host, port, path)
    if not _valid_host(host):
        return "--host must be a bare hostname or IP address", policy
    if not 1 <= port <= 65535:
        return "--port must be between 1 and 65535", policy
    return _path_error(path), policy


def _card_policy(args: argparse.Namespace) -> Optional[str]:
    """Return an error when `--public-url` is unusable or given without `--server-card`."""
    public_url = getattr(args, "public_url", None)
    if public_url is None:
        return None
    error = _public_url_error(public_url)
    if error:
        return error
    if not getattr(args, "server_card", False):
        return "--public-url requires --server-card"
    return None


def _http_policy(
    args: argparse.Namespace,
) -> tuple[Optional[str], Optional[tuple[str, int, str]]]:
    """Validate the HTTP bind policy; return `(error, (host, port, path) | None)`.

    `--host`, `--port`, `--path`, `--http-token-file`, `--server-card`, and `--public-url`
    apply only to the HTTP transports (`streamable-http`, legacy `sse`), so passing them with
    `stdio` is rejected instead of silently ignored. `--path` defaults to `/mcp` on
    `streamable-http` and `/sse` on `sse`.
    """
    given = _http_only_flags(args)
    if args.transport not in ("streamable-http", "sse"):
        return (
            (f"{', '.join(given)} require --transport streamable-http", None)
            if given
            else (
                None,
                None,
            )
        )
    error, policy = _bind_policy(args)
    if error:
        return error, None
    card_error = _card_policy(args)
    return (card_error, None) if card_error else (None, policy)


def _public_url_error(value: str) -> Optional[str]:
    """Reject public URLs a crawler could not use, or that would leak credentials."""
    from urllib.parse import urlsplit

    if len(value) > 2048:
        return "--public-url is too long"
    try:
        parts = urlsplit(value)
        # An out-of-range port raises ValueError while the property is read.
        if parts.port is not None and parts.port < 1:
            return "--public-url port is out of range"
    except ValueError:
        return "--public-url is not a valid URL"
    problems = (
        (parts.scheme not in ("http", "https") or not parts.hostname, "an absolute http(s) URL"),
        (bool(parts.username or parts.password), "no embedded credentials"),
        (bool(parts.query or parts.fragment), "no query or fragment"),
    )
    for hit, message in problems:
        if hit:
            return f"--public-url must be {message}"
    return None


def _valid_bearer(value: str) -> bool:
    """Return True for a plausible bearer token: non-empty printable ASCII, bounded length."""
    return bool(value) and len(value) <= 8192 and all(33 <= ord(ch) <= 126 for ch in value)


def _bearer_policy_error(args: argparse.Namespace) -> Optional[str]:
    """Validate the bearer configuration **without resolving the secret**.

    The resolved token never enters this function's return value, so a caller that prints the
    result cannot print a credential by construction — the sentence is either `None` or one of
    the fixed strings below. Splitting validation from resolution is what removes the tuple that
    used to carry `(error, token)` back to the launcher, where the two elements are one taint
    path to the stderr message.
    """
    if args.transport not in ("streamable-http", "sse"):
        return None
    env = os.environ.get("GFT_MCP_HTTP_TOKEN")
    if args.http_token_file is not None and env:
        return "pass either --http-token-file or GFT_MCP_HTTP_TOKEN, not both"
    if env is not None and not _valid_bearer(env):
        return "GFT_MCP_HTTP_TOKEN must be 1..8192 printable ASCII characters"
    return None


def _http_bearer(args: argparse.Namespace) -> Optional[str]:
    """Resolve the streamable-http bearer token, or return `None` when it is not configured.

    Call this only after `_bearer_policy_error` returned `None`: an unusable token file is a
    startup failure, so it raises instead of returning a second value that the caller would have
    to carry around next to the secret. The prefixed message keeps the operator-facing text the
    launcher prints (`--http-token-file: <reason>`).
    """
    if args.transport not in ("streamable-http", "sse"):
        return None
    if args.http_token_file is not None:
        try:
            return read_token_file(args.http_token_file)
        except GofileError as exc:
            raise GofileError(exc.code, f"--http-token-file: {exc}") from None
        except OSError as exc:
            raise GofileError("FILESYSTEM_ERROR", f"--http-token-file: {exc}") from None
    return os.environ.get("GFT_MCP_HTTP_TOKEN") or None


def _bounds_error(args: argparse.Namespace) -> Optional[str]:
    """Reject out-of-range numeric policy at startup instead of failing per call."""
    for flag, low, high, inclusive in _BOUNDS:
        value = getattr(args, flag.lstrip("-").replace("-", "_"))
        below = value < low if inclusive else value <= low
        if below or value > high:
            upper = "unlimited" if high == float("inf") else str(int(high))
            lower = str(int(low)) if inclusive else f">{int(low)}"
            return f"{flag} must be between {lower} and {upper} (got {value})"
    return None
