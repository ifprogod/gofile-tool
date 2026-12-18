"""Client-side idempotency intents for uploads.

Gofile has no server-side idempotency key, so a retry after a lost response must be
answered from local state instead of re-sending: an intent record moves
``inflight`` -> ``done`` around the mutation, and a later run with the same key
replays the stored result rather than uploading twice.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Optional

from gofile_tool.errors import GofileError

MAX_INTENT_BYTES = 8 * 1024 * 1024
_AUTO_BUCKET_SECONDS = 600
_STATES = frozenset({"inflight", "done"})


def _state_dir() -> Path:
    """Return ``~/.local/state/gofile-tool/intents`` (or the XDG equivalent)."""
    xdg = os.environ.get("XDG_STATE_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local" / "state"
    return base / "gofile-tool" / "intents"


def intent_path(key: str) -> Path:
    """Return the intent file for `key`; the filename is its SHA-256 (safe charset)."""
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return _state_dir() / f"{digest}.json"


def resolve_key(
    explicit: Optional[str], plan_hash: str, dest: str, *, now: Optional[float] = None
) -> Optional[str]:
    """Return the idempotency key for one run, or `None` when the feature is off.

    ``auto`` derives a key from the plan hash, destination, and a 10-minute bucket so
    an agent's rapid retries collide while unrelated runs do not.
    """
    if explicit is None:
        return None
    if explicit != "auto":
        return explicit
    moment = time.time() if now is None else now
    bucket = int(moment // _AUTO_BUCKET_SECONDS)
    material = f"{plan_hash}\n{dest}\n{bucket}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def load(key: str) -> Optional[dict[str, Any]]:
    """Load the intent for `key`; `None` when absent. A corrupt file fails closed."""
    path = intent_path(key)
    try:
        if path.is_symlink():
            raise GofileError("UNSAFE_PATH", f"Intent file must not be a symlink: {path}")
        # Enforce the size bound *before* materializing the file: read_text on
        # an arbitrarily large intent would exhaust memory before any check
        # could run, so the stat guard fails with the documented SCHEMA_ERROR.
        if path.stat().st_size > MAX_INTENT_BYTES:
            raise GofileError("SCHEMA_ERROR", "Idempotency intent file is too large")
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise GofileError("FILESYSTEM_ERROR", f"Cannot read idempotency intent: {exc}") from None
    try:
        record = json.loads(raw)
    except (ValueError, RecursionError):
        raise GofileError("SCHEMA_ERROR", "Idempotency intent file is malformed") from None
    if (
        not isinstance(record, dict)
        or record.get("key") != key
        or record.get("state") not in _STATES
    ):
        raise GofileError("SCHEMA_ERROR", "Idempotency intent file has an unexpected shape")
    return record


def save(record: dict[str, Any]) -> None:
    """Atomically write an intent record (mode 0600) for `record['key']`."""
    key = record.get("key")
    if not isinstance(key, str) or not key:
        raise GofileError("INVALID_INPUT", "Intent record requires a non-empty key")
    if record.get("state") not in _STATES:
        raise GofileError("INVALID_INPUT", "Intent state must be inflight or done")
    path = intent_path(key)
    payload = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
    if len(payload.encode("utf-8")) > MAX_INTENT_BYTES:
        raise GofileError("SCHEMA_ERROR", "Idempotency intent result is too large to store")
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    except OSError as exc:
        raise GofileError("FILESYSTEM_ERROR", f"Cannot create intent directory: {exc}") from None
    temp = path.with_name(path.name + f".tmp{os.getpid()}")
    try:
        fd = os.open(
            temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600
        )
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    except OSError as exc:
        try:
            temp.unlink()
        except OSError:
            pass
        raise GofileError("FILESYSTEM_ERROR", f"Cannot write idempotency intent: {exc}") from None
    try:
        os.chmod(path, 0o600)
    except OSError:
        # The create mode already yields 0600 under a sane umask; a failed chmod on an
        # exotic filesystem must not fail the mutation that already succeeded.
        pass


def mark_inflight(key: str, **fields: Any) -> dict[str, Any]:
    """Write an `inflight` intent for `key` and return it."""
    record: dict[str, Any] = {"key": key, "state": "inflight", "ts": time.time()}
    record.update(fields)
    save(record)
    return record


def mark_done(key: str, result: Any, **fields: Any) -> dict[str, Any]:
    """Write a `done` intent carrying the original result for later replay."""
    record: dict[str, Any] = {
        "key": key,
        "state": "done",
        "ts": time.time(),
        "result": result,
    }
    record.update(fields)
    save(record)
    return record
