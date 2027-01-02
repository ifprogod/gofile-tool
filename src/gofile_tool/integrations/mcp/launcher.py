"""Dedicated MCP v2 launcher supporting `stdio` and `streamable-http` transports."""

import argparse
import json
import os
import socket
import sys
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Callable, Optional, cast

from gofile_tool import __version__
from gofile_tool.cli.parser.help_format import GftHelpFormatter
from gofile_tool.cli.units import byte_rate, byte_size, duration
from gofile_tool.errors import GofileError

from .launcher_policy import (
    DEFAULT_HTTP_HOST,
    DEFAULT_HTTP_PATH,
    DEFAULT_HTTP_PORT,
    MIN_RESULT_BYTES,
    _bearer_policy_error,
    _bounds_error,
    _http_bearer,
    _http_policy,
    _is_loopback,
    _preflight_bind,
    _Server,
    _transport_security,
    redact,
)

if TYPE_CHECKING:  # pragma: no cover - import cycle free typing-only dependency
    pass


def _card_endpoint(
    args: argparse.Namespace, host: str, port: int, path: str, has_bearer: bool
) -> str:
    """Return the URL the server card advertises for this transport."""
    if args.public_url is not None:
        return str(args.public_url)
    scheme = "https" if has_bearer else "http"
    return f"{scheme}://{host}:{port}{path}"


def _install_guards(
    server: _Server,
    transport: str,
    http_bearer: Optional[str],
    server_card: bool,
    card_endpoint: str,
) -> None:
    """Wrap the SDK app factory with the bearer guard, then the public server card.

    The card is installed last so it is the outermost middleware: a crawler reaches it
    without a credential, while every other request still hits the bearer guard.
    """
    from gofile_tool.integrations.mcp.auth import install_bearer_guard, install_server_card

    factory = "sse_app" if transport == "sse" else "streamable_http_app"
    if http_bearer is not None:
        install_bearer_guard(server, http_bearer, factory=factory)
    if server_card:
        install_server_card(
            server,
            transport="sse" if transport == "sse" else "streamable-http",
            endpoint=card_endpoint,
            auth="bearer" if http_bearer is not None else "none",
            name="gofile-tool",
            version=__version__,
            factory=factory,
        )


def _serve_http(
    server: _Server,
    http_policy: tuple[str, int, str],
    http_bearer: Optional[str],
    transport: str,
    server_card: bool = False,
    card_endpoint: str = "",
) -> int:
    """Bind-check, guard, and serve an HTTP transport (`streamable-http` or `sse`); exit code."""
    host, port, path = http_policy
    bind_error = _preflight_bind(host, port)
    if bind_error:
        print(f"Invalid MCP policy: {bind_error}", file=sys.stderr)
        return 2
    if not _is_loopback(host):
        hint = (
            ""
            if http_bearer
            else "; pass --http-token-file to require a bearer token from every client"
        )
        print(
            f"warning: MCP HTTP transport is bound to {host}; every client that can reach it "
            f"can call the granted tools{hint}",
            file=sys.stderr,
        )
    _install_guards(server, transport, http_bearer, server_card, card_endpoint)
    if transport == "sse":
        server.run(
            transport="sse",
            host=host,
            port=port,
            sse_path=path,
            transport_security=_transport_security(host),
        )
    else:
        server.run(
            transport="streamable-http",
            host=host,
            port=port,
            streamable_http_path=path,
            transport_security=_transport_security(host),
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Return the `gft-mcp` option parser shared by the launcher and `gft help mcp`."""
    parser = argparse.ArgumentParser(
        prog="gft-mcp",
        description=__doc__,
        # `gft mcp` is the CLI spelling of this entry point; both forms take the same options.
        epilog="Example: gft mcp --read-root ./data",
        formatter_class=GftHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"gft-mcp {__version__}")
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
        choices=("stdio", "streamable-http", "sse"),
        default="stdio",
        help="MCP transport mode: stdio (default), streamable-http, or sse (legacy clients)",
    )
    parser.add_argument(
        "--progress",
        action="store_true",
        help=(
            "emit MCP progress notifications (start, 10%% milestones, completion) for the "
            "transfer tools when the client supplies a progressToken"
        ),
    )
    parser.add_argument(
        "--http-token-file",
        help=(
            "private 0600 file holding the bearer token every streamable-http client must send "
            "as Authorization: Bearer (env alternative: GFT_MCP_HTTP_TOKEN)"
        ),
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
        "--list-tools",
        action="store_true",
        help="print the registered tools, resources, templates, and prompts as JSON, then exit",
    )
    parser.add_argument(
        "--bind-test",
        action="store_true",
        help="bind the HTTP host/port, print the result as JSON, and exit without serving",
    )
    parser.add_argument(
        "--server-card",
        action="store_true",
        help=(
            "publish GET /.well-known/mcp/server-card.json (transport, auth scheme, granted "
            "tools) so a directory crawler can read the surface without a session; requires "
            "--transport streamable-http and is off by default because it makes the grants public"
        ),
    )
    parser.add_argument(
        "--public-url",
        help=(
            "absolute http(s) URL advertised in the server card (default: the bind address); "
            "requires --server-card"
        ),
    )
    parser.add_argument(
        "--path",
        help=(
            f"HTTP endpoint path (default {DEFAULT_HTTP_PATH} for streamable-http, /sse for sse)"
        ),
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
    return parser


def _bind_test(host: str, port: int) -> int:
    """Bind `host:port` once, report the outcome as JSON, and release the port immediately."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((host, port))
            bound = probe.getsockname()[1]
        except OSError as cause:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "host": host,
                        "port": port,
                        "error": cause.strerror or str(cause),
                    },
                    sort_keys=True,
                )
            )
            return 2
    print(json.dumps({"ok": True, "host": host, "port": bound}, sort_keys=True))
    return 0


def _build_server(args: argparse.Namespace) -> Any:
    """Construct the MCP server from one parsed launcher namespace."""
    from gofile_tool.integrations.mcp.server import create_server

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
        progress=args.progress,
    )
    return server


def _list_tools(server: Any) -> int:
    """Print the registrations this policy would publish, then exit."""
    import asyncio

    tools = asyncio.run(server.list_tools())
    resources = asyncio.run(server.list_resources())
    templates = asyncio.run(server.list_resource_templates())
    prompts = asyncio.run(server.list_prompts())
    print(
        json.dumps(
            {
                "server": "gofile-tool",
                "version": __version__,
                "tools": [tool.name for tool in tools],
                "resources": [resource.uri for resource in resources],
                "resource_templates": [item.uri_template for item in templates],
                "prompts": [prompt.name for prompt in prompts],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _policy_error(args: argparse.Namespace) -> str:
    """Return the first policy error, or "" when the configuration is acceptable.

    This is the whole "can this launcher start" decision, and no credential is in scope while it
    is made: the bearer token is only resolved afterwards, by `_http_bearer`, and only on the
    success path. That ordering is deliberate — the launcher prints this string to stderr, where
    a resolved secret must never appear.
    """
    http_error, _http_policy_value = _http_policy(args)
    return _bounds_error(args) or http_error or _bearer_policy_error(args) or ""


def _http_bind(args: argparse.Namespace) -> Optional[tuple[str, int, str]]:
    """Return the validated `(host, port, path)`; `_policy_error` has already accepted it."""
    return _http_policy(args)[1]


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Parse launcher options, start the MCP server, and return the exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.bind_test:
        # A bind test never serves, so it runs before the serving policy checks; it is the
        # way to answer "is this host:port free?" without starting a transport.
        return _bind_test(
            args.host or DEFAULT_HTTP_HOST,
            0 if args.port is None else args.port,
        )
    error = _policy_error(args)
    if error:
        print(f"Invalid MCP policy: {redact(error)}", file=sys.stderr)
        return 2
    http_policy = _http_bind(args)
    try:
        # The secret is resolved here, after the policy has been accepted, and it is only ever
        # handed to the HTTP transport — never to a print or a log line.
        http_bearer = _http_bearer(args)
        server = _build_server(args)
    except ImportError:
        print("MCP requires Python >=3.11 and pip install 'gofile-tool[mcp]'.", file=sys.stderr)
        return 2
    except (GofileError, OSError) as exc:
        # Startup failures are operator configuration, never remote content: report the
        # reason so missing scopes, roots, or tokens can be fixed.
        print(f"Invalid MCP policy: {redact(str(exc))}", file=sys.stderr)
        return 2
    if args.list_tools:
        return _list_tools(server)
    if http_policy is None:
        server.run(transport=args.transport)
        return 0
    host, port, path = http_policy
    return _serve_http(
        server,
        http_policy,
        http_bearer,
        args.transport,
        args.server_card,
        _card_endpoint(args, host, port, path, http_bearer is not None),
    )
