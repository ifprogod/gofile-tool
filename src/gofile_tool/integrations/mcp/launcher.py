"""Dedicated MCP v2 launcher supporting `stdio` and `streamable-http` transports."""

import argparse
import ipaddress
import os
import re
import socket
import sys
from typing import TYPE_CHECKING, Any, Callable, Optional, Protocol, Sequence, cast

from gofile_tool.cli.units import byte_rate, byte_size, duration
from gofile_tool.errors import GofileError

if TYPE_CHECKING:  # pragma: no cover - import cycle free typing-only dependency
    from mcp.server.transport_security import TransportSecuritySettings

MIN_RESULT_BYTES = 1024
# The `streamable-http` bind policy is explicit: the SDK defaults are never relied on.
DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8000
DEFAULT_HTTP_PATH = "/mcp"
# Hosts the SDK protects against DNS rebinding by itself; every other loopback address
# gets the same protection from this launcher.
_SDK_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
_HOST_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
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
    def run(self, *, transport: str, **kwargs: Any) -> None: ...


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _valid_host(host: str) -> bool:
    """Accept an IP literal or a syntactically valid hostname, nothing else.

    `host:port` forms, paths and other mistakes are rejected here so the operator gets a
    policy error instead of a silent failure inside the HTTP server.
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

    The SDK enables it only for three literal loopback hosts; any other address in
    127.0.0.0/8 is protected here as well. A non-loopback bind is left to the SDK default
    (no allowlist) because a reverse proxy or tunnel legitimately rewrites `Host`.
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


def _http_policy(
    args: argparse.Namespace,
) -> tuple[Optional[str], Optional[tuple[str, int, str]]]:
    """Validate the HTTP bind policy; return `(error, (host, port, path) | None)`.

    `--host`, `--port`, and `--path` only mean something for `streamable-http`, so passing
    them with `stdio` is rejected instead of silently ignored.
    """
    given = [
        flag
        for flag, value in (("--host", args.host), ("--port", args.port), ("--path", args.path))
        if value is not None
    ]
    if args.transport != "streamable-http":
        if given:
            return f"{', '.join(given)} require --transport streamable-http", None
        return None, None
    host = args.host if args.host is not None else DEFAULT_HTTP_HOST
    if not _valid_host(host):
        return "--host must be a bare hostname or IP address", None
    port = args.port if args.port is not None else DEFAULT_HTTP_PORT
    if not 1 <= port <= 65535:
        return "--port must be between 1 and 65535", None
    path = args.path if args.path is not None else DEFAULT_HTTP_PATH
    if (
        not path.startswith("/")
        or len(path) > 256
        or any(ch.isspace() or ch in "?#" for ch in path)
    ):
        return "--path must start with '/' and contain no query, fragment, or whitespace", None
    return None, (host, port, path)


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


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--read-root", required=True, help="dedicated existing local read directory"
    )
    parser.add_argument("--download-root", help="grant download writes to this existing directory")
    parser.add_argument(
        "--allow-network",
        action="store_true",
        help="register remote tools; requires GOFILE_TOKEN and an authorized account",
    )
    parser.add_argument(
        "--allow-account",
        action="store_true",
        help="register `gofile_quota` and `gofile_dedup` read-only account tools (requires --allow-network)",
    )
    parser.add_argument(
        "--allow-tree",
        action="store_true",
        help="register `gofile_tree` recursive folder listing tool (requires --allow-network)",
    )
    parser.add_argument(
        "--allow-pack",
        action="store_true",
        help="register `gofile_pack_inspect` gftpack manifest & parity tool (requires --allow-network)",
    )
    parser.add_argument(
        "--allow-repo",
        action="store_true",
        help="register `gofile_repo_snapshots` FastCDC snapshot listing tool (requires --allow-network)",
    )
    parser.add_argument(
        "--allow-resources",
        action="store_true",
        help="register `gofile://content/{code}` bounded resource preview (requires --allow-network)",
    )
    parser.add_argument(
        "--allow-upload",
        action="store_true",
        help="register scoped `gofile_upload` tool (requires --allow-network and --upload-folder-id)",
    )
    parser.add_argument(
        "--upload-folder-id",
        help="owned destination folder UUID for scoped `gofile_upload`",
    )
    parser.add_argument(
        "--scope",
        action="append",
        default=None,
        help=(
            "grant an OAuth-style scope (repeatable): gofile:read, gofile:account:read, "
            "gofile:tree:read, gofile:write, gofile:plan, gofile:repo, gofile:resources"
        ),
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport mode: stdio (default) or streamable-http",
    )
    parser.add_argument(
        "--host",
        help=(
            "streamable-http bind address "
            f"(default {DEFAULT_HTTP_HOST}; a non-loopback address is warned about)"
        ),
    )
    parser.add_argument(
        "--port",
        type=int,
        help=f"streamable-http TCP port 1..65535 (default {DEFAULT_HTTP_PORT})",
    )
    parser.add_argument(
        "--path",
        help=f"streamable-http endpoint path (default {DEFAULT_HTTP_PATH})",
    )
    parser.add_argument(
        "--auth-mode",
        choices=("browser", "quickjs", "auto", "api"),
        default="auto",
        help="website-token provider: auto (default), quickjs, browser, or api",
    )
    parser.add_argument(
        "--max-plan-files",
        type=int,
        default=1000,
        help="maximum `max_files` argument permitted per tool call (1..10000000, default 1000)",
    )
    parser.add_argument(
        "--max-file-bytes",
        type=byte_size,
        default=64 * 1024 * 1024,
        help="per-file size cap in bytes (default 64MiB; pass 0 for unlimited)",
    )
    parser.add_argument(
        "--download-workers",
        type=int,
        default=2,
        help="concurrent download workers per call (1..1024, default 2)",
    )
    parser.add_argument(
        "--download-segments",
        type=int,
        default=1,
        help="parallel HTTP Range segments per file (1..128, default 1)",
    )
    parser.add_argument(
        "--download-rate",
        type=byte_rate,
        default=2 * 1024 * 1024,
        help="bandwidth limit in bytes/sec (default 2MiB/s; 0 unlimited)",
    )
    parser.add_argument(
        "--request-timeout",
        type=duration,
        default=10.0,
        help="per-request HTTP timeout (default 10s)",
    )
    parser.add_argument(
        "--operation-deadline",
        type=duration,
        default=60.0,
        help="per-tool-call deadline (default 60s)",
    )
    parser.add_argument(
        "--retries", type=int, default=0, help="HTTP retry count (0..100, default 0)"
    )
    parser.add_argument(
        "--max-concurrent",
        type=int,
        default=1,
        help="simultaneous in-flight MCP tool calls before BUSY (default 1)",
    )
    parser.add_argument(
        "--max-result-bytes",
        type=byte_size,
        default=128 * 1024,
        help=f"serialized JSON response ceiling (default 128KiB, minimum {MIN_RESULT_BYTES})",
    )
    args = parser.parse_args(argv)
    bounds_error = _bounds_error(args)
    if bounds_error:
        print(f"Invalid MCP policy: {bounds_error}", file=sys.stderr)
        return 2
    http_error, http_policy = _http_policy(args)
    if http_error:
        print(f"Invalid MCP policy: {http_error}", file=sys.stderr)
        return 2
    try:
        from gofile_tool.integrations.mcp.server import create_server
    except ImportError:
        print("MCP requires Python >=3.10 and pip install 'gofile-tool[mcp]'.", file=sys.stderr)
        return 2
    try:
        max_bytes = None if args.max_file_bytes == 0 else args.max_file_bytes
        scope_policy = None
        if args.scope:
            from gofile_tool.integrations.mcp.scopes import ScopePolicy

            scope_policy = ScopePolicy(args.scope)
        server = cast(Callable[..., _Server], create_server)(
            args.read_root,
            download_root=args.download_root,
            allow_network=args.allow_network,
            allow_account=args.allow_account,
            allow_tree=args.allow_tree,
            allow_pack=args.allow_pack,
            allow_repo=args.allow_repo,
            allow_resources=args.allow_resources,
            allow_upload=args.allow_upload,
            upload_folder_id=args.upload_folder_id,
            token=os.environ.get("GOFILE_TOKEN"),
            password=os.environ.get("GOFILE_PASSWORD"),
            auth_mode=args.auth_mode,
            max_plan_files=args.max_plan_files,
            max_file_bytes=max_bytes,
            download_workers=args.download_workers,
            download_segments=args.download_segments,
            download_rate=args.download_rate,
            request_timeout=args.request_timeout,
            operation_deadline=args.operation_deadline,
            retries=args.retries,
            max_concurrent=args.max_concurrent,
            max_result_bytes=args.max_result_bytes,
            scope_policy=scope_policy,
        )
    except (GofileError, OSError) as exc:
        # Startup failures are operator configuration, never remote content; report the
        # reason so missing scopes, roots or tokens can be fixed without guesswork.
        print(f"Invalid MCP policy: {exc}", file=sys.stderr)
        return 2
    if http_policy is None:
        server.run(transport=args.transport)
        return 0
    host, port, path = http_policy
    bind_error = _preflight_bind(host, port)
    if bind_error:
        print(f"Invalid MCP policy: {bind_error}", file=sys.stderr)
        return 2
    if not _is_loopback(host):
        print(
            f"warning: MCP HTTP transport is bound to {host}; every client that can reach it "
            "can call the granted tools",
            file=sys.stderr,
        )
    server.run(
        transport=args.transport,
        host=host,
        port=port,
        streamable_http_path=path,
        transport_security=_transport_security(host),
    )
    return 0
