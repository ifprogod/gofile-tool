"""HTTP transport guards: the bearer-token guard and the public server card (pure ASGI).

Both middlewares are pure ASGI on purpose: buffering middleware breaks the transports'
event streams. They are installed by the launcher in this order, so the card is the
outermost layer:

1. :class:`BearerAuthMiddleware` — requires ``Authorization: Bearer <token>`` on every request
   when ``--http-token-file`` is set;
2. :class:`ServerCardMiddleware` — answers ``GET /.well-known/mcp/server-card.json`` without
   a credential, because a directory crawler has none, and describes only surface metadata
   (names, titles, descriptions, transport, auth scheme) — never a token, a root path, or a
   result payload. It is off by default: publishing the granted tool names is an operator
   decision, so ``--server-card`` is required.
"""

from __future__ import annotations

import hmac
import json
from collections.abc import Awaitable
from typing import Any, Callable

Scope = dict[str, Any]
Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]

_BEARER_PREFIX = b"bearer "

#: Well-known path a directory crawler fetches to learn the surface without a session.
SERVER_CARD_PATH = "/.well-known/mcp/server-card.json"


class BearerAuthMiddleware:
    """Require ``Authorization: Bearer <token>`` on every HTTP request.

    A pure ASGI middleware on purpose: Starlette's ``BaseHTTPMiddleware`` buffers responses and
    breaks the SDK's server-sent-event streams. Lifespan scopes pass through untouched so the
    session manager still starts and stops.
    """

    def __init__(self, app: Callable[..., Awaitable[None]], *, token: str) -> None:
        self.app = app
        self._expected = token.encode("ascii")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        presented = next(
            (
                value
                for name, value in scope.get("headers") or ()
                if name.lower() == b"authorization"
            ),
            None,
        )
        if presented is None or not _matches(presented, self._expected):
            await _send_unauthorized(send)
            return
        await self.app(scope, receive, send)


def _matches(presented: bytes, expected: bytes) -> bool:
    scheme, separator, secret = presented.partition(b" ")
    return bool(separator) and scheme.lower() == b"bearer" and hmac.compare_digest(secret, expected)


async def _send_unauthorized(send: Send) -> None:
    body = b'{"error":"unauthorized","detail":"a valid Authorization: Bearer token is required"}'
    await send(
        {
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"www-authenticate", b'Bearer realm="gft-mcp"'),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def install_bearer_guard(server: Any, token: str, *, factory: str = "streamable_http_app") -> None:
    """Wrap an SDK app factory (``streamable_http_app`` or ``sse_app``) with the guard.

    ``MCPServer.run`` builds the Starlette app internally, so the launcher wraps the public
    factory on the instance before delegating to ``run`` unchanged.
    """
    app_factory = getattr(server, factory, None)
    if not callable(app_factory):  # pragma: no cover - defensive: MCPServer always has it
        raise RuntimeError(f"{factory} is unavailable")

    def guarded(**kwargs: Any) -> Any:
        app = app_factory(**kwargs)
        app.add_middleware(BearerAuthMiddleware, token=token)
        return app

    setattr(server, factory, guarded)


async def build_card(
    server: Any, *, transport: str, endpoint: str, auth: str, name: str, version: str
) -> dict[str, Any]:
    """Return the card for a running server, derived from its live registrations."""
    tools = await server.list_tools()
    resources = await server.list_resources()
    templates = await server.list_resource_templates()
    prompts = await server.list_prompts()
    return {
        "name": name,
        "version": version,
        "description": (
            "Local-first MCP server for Gofile: plan and verify uploads, inspect content "
            "metadata and trees, audit quota and duplicates, search folders, and download "
            "into an operator-granted root. Every tool is behind an explicit startup grant."
        ),
        "websiteUrl": "https://ifprogod.github.io/gofile-tool/",
        "transports": [
            {
                "type": transport,
                "url": endpoint,
                "authentication": {"type": auth},
            }
        ],
        "capabilities": {
            "tools": {"listChanged": False},
            "resources": {"subscribe": False, "listChanged": False},
            "prompts": {"listChanged": False},
        },
        "tools": [
            {
                "name": tool.name,
                "title": tool.title,
                "description": tool.description,
                "inputSchema": tool.input_schema,
            }
            for tool in tools
        ],
        "resources": [{"uri": str(item.uri), "name": item.name} for item in resources],
        "resourceTemplates": [
            {"uriTemplate": item.uriTemplate, "name": item.name} for item in templates
        ],
        "prompts": [{"name": prompt.name, "description": prompt.description} for prompt in prompts],
    }


class ServerCardMiddleware:
    """Answer ``GET /.well-known/mcp/server-card.json`` with the cached card.

    A pure ASGI middleware for the same reason as the bearer guard: buffering middleware
    breaks the transport's event streams. Every other request passes straight through.
    """

    def __init__(
        self,
        app: Callable[..., Awaitable[None]],
        *,
        server: Any,
        transport: str,
        endpoint: str,
        auth: str,
        name: str,
        version: str,
    ) -> None:
        self.app = app
        self._server = server
        self._transport = transport
        self._endpoint = endpoint
        self._auth = auth
        self._name = name
        self._version = version
        self._body: bytes | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") != SERVER_CARD_PATH:
            await self.app(scope, receive, send)
            return
        if scope.get("method") != "GET":
            await _send_not_found(send)
            return
        if self._body is None:
            card = await build_card(
                self._server,
                transport=self._transport,
                endpoint=self._endpoint,
                auth=self._auth,
                name=self._name,
                version=self._version,
            )
            self._body = json.dumps(card, sort_keys=True, ensure_ascii=True).encode("ascii")
        await _send_json(send, self._body)


async def _send_json(send: Send, body: bytes) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", b"public, max-age=300"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


async def _send_not_found(send: Send) -> None:
    body = b'{"error":"not_found","detail":"the server card answers GET only"}'
    await send(
        {
            "type": "http.response.start",
            "status": 405,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"allow", b"GET"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def install_server_card(
    server: Any,
    *,
    transport: str,
    endpoint: str,
    auth: str,
    name: str,
    version: str,
    factory: str = "streamable_http_app",
) -> None:
    """Wrap an SDK app factory so the card is answered before the bearer guard runs."""
    app_factory = getattr(server, factory, None)
    if not callable(app_factory):  # pragma: no cover - defensive: MCPServer always has it
        raise RuntimeError(f"{factory} is unavailable")

    def served(**kwargs: Any) -> Any:
        app = app_factory(**kwargs)
        app.add_middleware(
            ServerCardMiddleware,
            server=server,
            transport=transport,
            endpoint=endpoint,
            auth=auth,
            name=name,
            version=version,
        )
        return app

    setattr(server, factory, served)
