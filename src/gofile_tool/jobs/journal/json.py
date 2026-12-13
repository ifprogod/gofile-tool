"""Bounded atomic JSON job journal."""

import json
import os
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import SafeStore

MAX_JOURNAL = 512 * 1024 * 1024


JOURNAL_BACKENDS = ("json", "sqlite")


def _decode_journal(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_JOURNAL:
        raise GofileError("INVALID_INPUT", "Job journal exceeds size limit")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise GofileError("INVALID_INPUT", "Job journal is corrupt") from None
    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int
        or data.get("version") != 1
    ):
        raise GofileError("INVALID_INPUT", "Invalid or unsupported job journal")
    return data


class Journal:
    """Atomic JSON journal (default v1 format, scaled up to 512 MiB)."""

    def __init__(self, directory: Union[str, os.PathLike[str]]) -> None:
        self.store = SafeStore(directory, {"name": "state"})

    def __enter__(self) -> "Journal":
        self.store.__enter__()
        return self

    def __exit__(self, *args: object) -> None:
        self.store.__exit__(*args)

    def has_state(self) -> bool:
        """Report whether a snapshot was ever written, without decoding it."""
        return self.store.size(".part.json") is not None

    def read(self) -> Optional[dict[str, Any]]:
        """Return the decoded journal snapshot, or `None` when none was written."""
        try:
            with self.store.open(".part.json") as stream:
                raw = stream.read(MAX_JOURNAL + 1)
        except FileNotFoundError:
            return None
        return _decode_journal(raw)

    def write(self, data: object) -> None:
        """Write `data` as the journal snapshot, rejecting oversized or invalid state."""
        try:
            encoded = json.dumps(data).encode()
        except (TypeError, ValueError, RecursionError):
            raise GofileError("INVALID_INPUT", "Job journal is not JSON-serializable") from None
        if len(encoded) > MAX_JOURNAL:
            raise GofileError("INVALID_INPUT", "Job journal exceeds size limit")
        self.store.write_manifest(data)
