"""Partial stub for requests-toolbelt 1.x MultipartEncoder (project usage)."""

from typing import Any, Mapping, Optional

class MultipartEncoder:
    content_type: str
    len: int
    def __init__(
        self, fields: Mapping[str, Any], boundary: Optional[str] = None, encoding: str = "utf-8"
    ) -> None: ...
    def read(self, size: Optional[int] = -1) -> bytes: ...
