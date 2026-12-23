"""Bearer-token guard for the `streamable-http` transport (pure ASGI)."""

from __future__ import annotations

import hmac
from collections.abc import Awaitable
from typing import Any, Callable

Scope = dict[str, Any]
Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]

_BEARER_PREFIX = b"bearer "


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


def install_bearer_guard(server: Any, token: str) -> None:
    """Wrap the SDK app factory so every streamable-http app carries the guard.

    ``MCPServer.run`` builds the Starlette app internally, so the launcher wraps the public
    ``streamable_http_app`` factory on the instance before delegating to ``run`` unchanged.
    """
    factory = getattr(server, "streamable_http_app", None)
    if not callable(factory):  # pragma: no cover - defensive: MCPServer always has the factory
        raise RuntimeError("streamable-http app factory is unavailable")

    def guarded(**kwargs: Any) -> Any:
        app = factory(**kwargs)
        app.add_middleware(BearerAuthMiddleware, token=token)
        return app

    server.streamable_http_app = guarded
