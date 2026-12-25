"""Request-handler base: authentication, routing, and S3 XML replies."""

import hmac
from pathlib import Path
from typing import Optional, cast
from urllib.parse import parse_qs, unquote, urlsplit

from gofile_tool.gateways.http_errors import GuardedHandler, declared_length, spool_body
from gofile_tool.gateways.xml_codec import xml_esc

from .auth import _verify_sigv4
from .context import _S3Context


class _S3HandlerBase(GuardedHandler):
    """Behaviour shared by every S3 verb; the server attaches `s3_context` before handling."""

    ctx: _S3Context

    def setup(self) -> None:
        """Bind the gateway context and initialize the base handler."""
        self.ctx = cast(_S3Context, getattr(self.server, "s3_context"))
        super().setup()

    def log_message(self, format: str, *args: object) -> None:
        """Discard the default request log."""
        return None

    def _fail_response(self, status: int, message: str) -> None:
        code = {400: "InvalidArgument", 502: "BadGateway", 503: "SlowDown"}.get(
            status, "InternalError"
        )
        self._s3_error(status, code, message)

    def _authorized(self) -> bool:
        if not self.ctx.access_key:
            return True
        hdr = self.headers.get("Authorization", "")
        if hdr.startswith("Bearer "):
            expected = (
                self.ctx.access_key
                if not self.ctx.secret_key
                else f"{self.ctx.access_key}:{self.ctx.secret_key}"
            )
            return hmac.compare_digest(hdr[7:].strip().encode("utf-8"), expected.encode("utf-8"))
        if not self.ctx.secret_key:
            return False
        return _verify_sigv4(
            self.headers, self.command, self.path, self.ctx.access_key, self.ctx.secret_key
        )

    def _declared_length(self) -> Optional[int]:
        """Return the declared body length, or None when missing, chunked or invalid."""
        return declared_length(self.headers)

    def _spool_body(self, clen: int, name: str) -> Optional[Path]:
        """Stream the request body into a file under the gateway spool directory."""
        path = self.ctx.spool_root / name
        return path if spool_body(self.rfile, path, clen) else None

    def _xml_reply(self, status: int, xml_str: str) -> None:
        raw = ('<?xml version="1.0" encoding="UTF-8"?>' + xml_str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/xml")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _s3_error(self, status: int, code_str: str, message: str) -> None:
        self._xml_reply(
            status,
            f"<Error><Code>{xml_esc(code_str)}</Code><Message>{xml_esc(message)}</Message></Error>",
        )

    def _parse_route(self) -> tuple[str, str, dict[str, list[str]]]:
        parsed = urlsplit(self.path)
        raw_path = unquote(parsed.path).lstrip("/")
        qs = parse_qs(parsed.query, keep_blank_values=True)
        if not raw_path:
            return "", "", qs
        if "/" not in raw_path:
            return raw_path, "", qs
        bkt, key = raw_path.split("/", 1)
        return bkt, key, qs
