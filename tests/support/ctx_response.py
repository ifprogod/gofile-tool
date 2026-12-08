"""Context-manager HTTP response double for the transfer engine boundary tests."""

from __future__ import annotations

from typing import Any


class CtxResponse:
    def __init__(
        self,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        payload: dict[str, Any] | None = None,
        chunks: list[bytes] | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {}
        self._payload = payload or {}
        self._chunks = chunks or []

    def __enter__(self) -> CtxResponse:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload

    def iter_content(self, _sz: int = 1 << 20) -> Any:
        return iter(self._chunks)
