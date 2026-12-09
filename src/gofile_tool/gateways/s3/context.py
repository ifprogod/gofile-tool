"""Per-gateway state shared by every S3 request handler."""

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


@dataclass
class _S3Context:
    """Configuration for one gateway plus its mutable multipart staging table."""

    client: Any
    root_id: str
    bucket: str
    access_key: Optional[str]
    secret_key: Optional[str]
    spool_root: Path
    lock: threading.Lock = field(default_factory=threading.Lock)
    staging: dict[str, dict[str, Any]] = field(default_factory=dict)

    def deadline(self, default: float) -> float:
        """Return the client's transfer deadline, or `default` seconds from now."""
        return time.monotonic() + float(getattr(self.client, "deadline", default))
