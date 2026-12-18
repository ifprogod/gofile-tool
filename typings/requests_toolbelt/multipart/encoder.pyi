"""Partial stub for requests-toolbelt 1.x MultipartEncoder (project usage)."""

from collections.abc import Mapping
from typing import Any

class MultipartEncoder:
    content_type: str
    len: int
    def __init__(
        self, fields: Mapping[str, Any], boundary: str | None = None, encoding: str = "utf-8"
    ) -> None: ...
    def read(self, size: int | None = -1) -> bytes: ...
