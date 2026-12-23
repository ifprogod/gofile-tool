"""Multipart reads with bounded chunks, shared bandwidth budget and source checks."""

from collections.abc import Mapping
from typing import Any, BinaryIO, Optional, Protocol

from requests_toolbelt.multipart.encoder import MultipartEncoder

from gofile_tool import telemetry
from gofile_tool.filesystem.source import unchanged
from gofile_tool.transfers.limiter import BandwidthLimiter, _CancelSignal


class _UploadStreamClient(Protocol):
    limiter: BandwidthLimiter
    cancel_event: Optional[_CancelSignal]

    def remaining(self, end: float) -> float:
        """Return the seconds left before the deadline `end`."""
        ...


class GuardedEncoder(MultipartEncoder):
    """Multipart encoder that enforces the deadline, pacing, and source identity."""

    def __init__(
        self,
        fields: Mapping[str, Any],
        stream: BinaryIO,
        snapshot: Mapping[str, int],
        client: _UploadStreamClient,
        end: float,
    ) -> None:
        super().__init__(fields=fields)
        self.stream, self.snapshot, self.client, self.end = stream, snapshot, client, end

    def read(self, size: Optional[int] = -1) -> bytes:
        """Return the next bounded chunk after checking the deadline and the source."""
        self.client.remaining(self.end)
        unchanged(self.stream, self.snapshot)
        chunk_cap = 1 << 20
        data = super().read(chunk_cap if size is None or size < 0 else min(size, chunk_cap))
        self.client.limiter.consume(len(data), self.end, self.client.cancel_event)
        unchanged(self.stream, self.snapshot)
        telemetry.note_chunk(len(data))
        return data
