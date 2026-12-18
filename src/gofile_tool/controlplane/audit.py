"""Append-only, hash-chained audit records with cross-process writer locking."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.locks import lock_file

AUDIT_KEY_ENV = "GFT_AUDIT_KEY"
_AUDIT_KEY_MAX_BYTES = 8192
#: Default audit-log location (relative to the working directory) shared by
#: `keygen --audit`, `controlplane-*`, and `audit-verify`.
DEFAULT_AUDIT_LOG = Path(".gft-controlplane-audit.jsonl")

_TAIL_WINDOW = 65536


_LOCK_TIMEOUT = 5.0


_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")


@contextlib.contextmanager
def _writer_lock(path: Path) -> Iterator[None]:
    """Serialize writers across processes with an advisory sidecar lock.

    The sidecar is a separate file because the portable Windows adapter writes a lock byte, which
    must not land inside the audit log or the principal store. A busy lock is retried for
    `_LOCK_TIMEOUT` seconds before the caller sees `BUSY`.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        raise GofileError("FILESYSTEM_ERROR", f"Cannot open writer lock: {exc}") from None
    with os.fdopen(fd, "r+b") as lock:
        deadline = time.monotonic() + _LOCK_TIMEOUT
        while True:
            try:
                lock_file(lock.fileno())
                break
            except GofileError as exc:
                if exc.code != "BUSY" or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
        yield


def audit_key_path() -> Path:
    """Return ``~/.config/gofile-tool/audit-signing.key`` (or the XDG equivalent)."""
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
    return base / "gofile-tool" / "audit-signing.key"


def load_audit_signing_key() -> Optional[str]:
    """Return the Ed25519 private key (hex) for signing audit records, or `None`.

    The environment variable wins over the key file written by ``keygen --audit``; an
    absent configuration simply leaves records unsigned (the pre-signing behavior).
    """
    env_value = os.environ.get(AUDIT_KEY_ENV, "").strip()
    if env_value:
        return env_value
    path = audit_key_path()
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if path.stat().st_size > _AUDIT_KEY_MAX_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    private = data.get("private_key")
    return private if isinstance(private, str) and private else None


class AuditLog:
    """Hash-chained append-only JSONL audit log with tamper detection."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        signing_key: Optional[str] = None,
        key_loader: Optional[Callable[[], Optional[str]]] = None,
    ) -> None:
        self.path = Path(path)
        self.signing_key = signing_key
        # When set, `append` re-reads the key under the writer lock so a
        # concurrent `keygen --audit --force` rotation cannot strand a record
        # signed with the replaced key.
        self.key_loader = key_loader
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.path.with_name(self.path.name + ".lock")
        self._lock = threading.Lock()
        # Opening a log validates it and rejects a malformed complete line; only a final fragment
        # that a concurrent writer has not finished is tolerated. The operation that follows reports
        # it, and `append` refuses to extend such a log.
        self._last_hash = "0" * 64
        if self.path.exists():
            for record in self._read_records(tolerate_partial_tail=True):
                self._last_hash = str(record["hash"])

    @staticmethod
    def _parse_line(
        raw: bytes, line_number: int, *, tolerate_partial_tail: bool
    ) -> Optional[dict[str, Any]]:
        """Parse one log line; `None` means "an in-flight final fragment, stop reading"."""
        try:
            record = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            # A writer that is still appending leaves a final fragment without its newline
            # (possibly cut inside a multi-byte character). Readers ignore that fragment;
            # writers refuse to extend a log they cannot fully parse.
            if tolerate_partial_tail and not raw.endswith(b"\n"):
                return None
            raise GofileError(
                "SCHEMA_ERROR", f"Audit log line {line_number} is malformed"
            ) from None
        # Valid JSON of the wrong shape (a list, or an object without the
        # chain hash) must be reported, not crash the reader with a KeyError.
        if not isinstance(record, dict) or not isinstance(record.get("hash"), str):
            raise GofileError("SCHEMA_ERROR", f"Audit log line {line_number} is malformed")
        return record

    def _read_records(
        self, *, tolerate_partial_tail: bool = False, require_exists: bool = False
    ) -> list[dict[str, Any]]:
        """Read complete records; verification may require an existing log to fail closed."""
        records: list[dict[str, Any]] = []
        if not require_exists and not self.path.exists():
            return records
        try:
            # Decode per line so a truncated multi-byte character raises `UnicodeDecodeError` for
            # this line, not from the file iterator.
            with open(self.path, "rb") as stream:
                for line_number, raw in enumerate(stream, 1):
                    if not raw.strip():
                        continue
                    record = self._parse_line(
                        raw, line_number, tolerate_partial_tail=tolerate_partial_tail
                    )
                    if record is None:
                        break
                    records.append(record)
        except FileNotFoundError:
            if require_exists:
                raise GofileError("NOT_FOUND", f"Audit log not found: {self.path}") from None
            return records
        except OSError as exc:
            raise GofileError("FILESYSTEM_ERROR", f"Cannot read audit log: {exc}") from None
        return records

    def _head_hash(self) -> tuple[str, bool]:
        """Return `(chain head on disk, whether the log ends with a newline)`.

        Only the last `_TAIL_WINDOW` bytes are read, which keeps every append O(1) on a long log. A
        torn tail, a malformed last record, or a head outside the window falls back to a full parse
        that reports the offending line.
        """
        if not self.path.exists():
            return "0" * 64, True
        try:
            with open(self.path, "rb") as stream:
                stream.seek(0, os.SEEK_END)
                size = stream.tell()
                if size == 0:
                    return "0" * 64, True
                stream.seek(size - min(size, _TAIL_WINDOW))
                parts = stream.read(min(size, _TAIL_WINDOW)).split(b"\n")
        except OSError as exc:
            raise GofileError("FILESYSTEM_ERROR", f"Cannot read audit log: {exc}") from None
        # `parts[-1]` is whatever follows the final newline: empty for an intact log.
        terminated = parts[-1] == b""
        complete = [part for part in parts[:-1] if part.strip()]
        if not parts[-1].strip() and complete:
            try:
                record = json.loads(complete[-1])
            except (UnicodeDecodeError, ValueError, RecursionError):
                record = None
            if isinstance(record, dict) and isinstance(record.get("hash"), str):
                return str(record["hash"]), terminated
        records = self._read_records()
        return (str(records[-1]["hash"]) if records else "0" * 64), terminated

    @staticmethod
    def _canonical(payload: dict[str, Any]) -> str:
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    @classmethod
    def _digest(cls, previous: str, payload: dict[str, Any]) -> str:
        return hashlib.sha256((previous + cls._canonical(payload)).encode("utf-8")).hexdigest()

    def append(self, actor: str, action: str, **details: Any) -> dict[str, Any]:
        """Append one hash-chained audit record and return it."""
        # The chain head is re-read under the process lock so concurrent writers in other
        # processes extend one chain instead of forking it, and every record is fsynced.
        with self._lock, _writer_lock(self.lock_path):
            previous, terminated = self._head_hash()
            payload = {
                "ts": time.time(),
                "actor": actor,
                "action": action,
                "details": details,
                "prev": previous,
            }
            signing_key = self.key_loader() if self.key_loader is not None else self.signing_key
            try:
                record = {**payload, "hash": self._digest(previous, payload)}
                if signing_key:
                    from gofile_tool.transfers.signing import sign_bytes

                    record["sig"] = sign_bytes(
                        self._canonical(payload).encode("utf-8"), signing_key
                    )
                line = json.dumps(record, sort_keys=True, separators=(",", ":"))
            except (TypeError, ValueError):
                raise GofileError(
                    "INVALID_INPUT", "Audit details must be JSON-serializable"
                ) from None
            try:
                with open(self.path, "a", encoding="utf-8") as stream:
                    # A final record that lost its newline (a crash between its body and the
                    # newline) must be terminated first, or two records would share one line
                    # and the log would stop parsing.
                    stream.write(("" if terminated else "\n") + line + "\n")
                    stream.flush()
                    os.fsync(stream.fileno())
            except OSError as exc:
                raise GofileError(
                    "FILESYSTEM_ERROR", f"Cannot append to audit log: {exc}"
                ) from None
            self._last_hash = str(record["hash"])
            return record

    def verify(self, *, pubkey_hex: Optional[str] = None, strict: bool = False) -> dict[str, Any]:
        """Verify the hash chain (and each Ed25519 signature when `pubkey_hex` is given).

        With `pubkey_hex`, records without a `sig` are counted as unsigned and tolerated
        unless `strict`; a signature that does not authenticate its record fails the chain
        check at that index. This catches an operator who rewrites the whole log: the
        hashes would recompute, but the signatures cannot be forged.
        """
        from gofile_tool.transfers.signing import verify_bytes

        previous = "0" * 64
        count = 0
        checked = 0
        unsigned = 0
        with self._lock:
            records = self._read_records(tolerate_partial_tail=True, require_exists=True)
        for index, record in enumerate(records):
            claimed = record.get("hash")
            payload = {key: record.get(key) for key in ("ts", "actor", "action", "details", "prev")}
            expected = self._digest(previous, payload)
            if record.get("prev") != previous or claimed != expected:
                return {
                    "ok": False,
                    "records": count,
                    "broken_at": index,
                    "reason": "hash mismatch",
                }
            if pubkey_hex is not None:
                signature = record.get("sig")
                if not isinstance(signature, str) or not signature:
                    if strict:
                        return {
                            "ok": False,
                            "records": count,
                            "broken_at": index,
                            "reason": "missing signature",
                        }
                    unsigned += 1
                else:
                    canonical = self._canonical(payload).encode("utf-8")
                    if not verify_bytes(canonical, signature, pubkey_hex):
                        return {
                            "ok": False,
                            "records": count,
                            "broken_at": index,
                            "reason": "signature mismatch",
                        }
                    checked += 1
            previous = str(claimed)
            count += 1
        result: dict[str, Any] = {"ok": True, "records": count, "head": previous}
        if pubkey_hex is not None:
            result["signatures"] = {"checked": checked, "unsigned": unsigned}
        return result

    def tail(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return the last `limit` records of the log."""
        if limit <= 0:
            raise GofileError("INVALID_INPUT", "Audit tail limit must be positive")
        return self._read_records(tolerate_partial_tail=True)[-limit:]
