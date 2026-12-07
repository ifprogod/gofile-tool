"""Team control plane: RBAC, append-only audit records, and JSON persistence."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.locks import lock_file

ROLES = {
    "viewer": frozenset({"read:jobs", "read:audit", "read:metrics"}),
    "operator": frozenset(
        {"read:jobs", "read:audit", "read:metrics", "run:backup", "run:restore", "write:jobs"}
    ),
    "admin": frozenset(
        {
            "read:jobs",
            "read:audit",
            "read:metrics",
            "run:backup",
            "run:restore",
            "write:jobs",
            "manage:users",
            "manage:tokens",
        }
    ),
}

_TAIL_WINDOW = 65536
_LOCK_TIMEOUT = 5.0
_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class Principal:
    subject: str
    role: str
    token_sha256: str


@contextlib.contextmanager
def _writer_lock(path: Path) -> Iterator[None]:
    """Serialize writers across processes with an advisory sidecar lock.

    The sidecar is a separate file because the portable Windows adapter writes a lock byte,
    which must never land inside the audit log or the principal store. A busy lock is
    retried for `_LOCK_TIMEOUT` seconds before the caller sees `BUSY`.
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


class AuditLog:
    """Hash-chained append-only JSONL audit log with tamper detection."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.path.with_name(self.path.name + ".lock")
        self._lock = threading.Lock()
        # Opening a log validates it (a malformed complete line is rejected here), but a
        # final fragment that a concurrent writer has not finished is tolerated: the
        # operation that follows reports it, and `append` refuses to extend such a log.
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

    def _read_records(self, *, tolerate_partial_tail: bool = False) -> list[dict[str, Any]]:
        """Read every complete record; readers may skip a final fragment still being written."""
        records: list[dict[str, Any]] = []
        if not self.path.exists():
            return records
        try:
            # Binary lines keep a truncated multi-byte character a `UnicodeDecodeError` on
            # this line instead of an exception raised from the middle of the file iterator.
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
            return records
        except OSError as exc:
            raise GofileError("FILESYSTEM_ERROR", f"Cannot read audit log: {exc}") from None
        return records

    def _head_hash(self) -> tuple[str, bool]:
        """Return `(chain head on disk, whether the log ends with a newline)`.

        Reading only the last `_TAIL_WINDOW` bytes keeps every append O(1) on a long log.
        A torn tail, a malformed last record, or a head outside the window falls back to a
        full parse, which reports the offending line.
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
    def _digest(previous: str, payload: dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256((previous + canonical).encode("utf-8")).hexdigest()

    def append(self, actor: str, action: str, **details: Any) -> dict[str, Any]:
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
            try:
                record = {**payload, "hash": self._digest(previous, payload)}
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

    def verify(self) -> dict[str, Any]:
        previous = "0" * 64
        count = 0
        with self._lock:
            records = self._read_records(tolerate_partial_tail=True)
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
            previous = str(claimed)
            count += 1
        return {"ok": True, "records": count, "head": previous}

    def tail(self, limit: int = 100) -> list[dict[str, Any]]:
        if limit <= 0:
            raise GofileError("INVALID_INPUT", "Audit tail limit must be positive")
        return self._read_records(tolerate_partial_tail=True)[-limit:]


class ControlPlane:
    """Durable RBAC registry (token hashes on disk) with a hash-chained audit trail.

    Principals live in a `0600` JSON store next to the audit log, so a token issued by one
    process authenticates in the next one and a subject cannot be created twice.
    """

    def __init__(
        self,
        audit_path: str | os.PathLike[str],
        principals_path: Optional[str | os.PathLike[str]] = None,
    ) -> None:
        self.audit = AuditLog(audit_path)
        self.principals_path = (
            Path(principals_path)
            if principals_path is not None
            else self.audit.path.with_suffix(".principals.json")
        )
        self._lock_path = self.principals_path.with_name(self.principals_path.name + ".lock")
        self._lock = threading.Lock()

    def _read_store(self) -> dict[str, Principal]:
        """Load and validate the principal store; an absent store is an empty registry."""
        if self.principals_path.is_symlink():
            raise GofileError("UNSAFE_PATH", "Symlink principal store rejected")
        try:
            raw = self.principals_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeDecodeError):
            raise GofileError("SCHEMA_ERROR", "Principal store is unreadable") from None
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            raise GofileError("SCHEMA_ERROR", "Principal store is malformed") from None
        entries = data.get("principals") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise GofileError("SCHEMA_ERROR", "Principal store is malformed")
        principals: dict[str, Principal] = {}
        for entry in entries:
            subject = entry.get("subject") if isinstance(entry, dict) else None
            role = entry.get("role") if isinstance(entry, dict) else None
            digest = entry.get("token_sha256") if isinstance(entry, dict) else None
            if (
                not isinstance(subject, str)
                or not subject
                or not isinstance(role, str)
                or role not in ROLES
                or not isinstance(digest, str)
                or not _SHA256_HEX.fullmatch(digest)
            ):
                raise GofileError("SCHEMA_ERROR", "Principal store is malformed")
            principals[subject] = Principal(subject=subject, role=role, token_sha256=digest)
        return principals

    def _write_store(self, principals: Mapping[str, Principal]) -> None:
        """Replace the store atomically (temp file, fsync, rename) with mode `0600`."""
        document = {
            "version": 1,
            "principals": [
                {"subject": p.subject, "role": p.role, "token_sha256": p.token_sha256}
                for p in principals.values()
            ],
        }
        tmp: Optional[Path] = None
        try:
            self.principals_path.parent.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(
                prefix=self.principals_path.name + ".",
                suffix=".tmp",
                dir=self.principals_path.parent,
            )
            tmp = Path(name)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(document, stream, sort_keys=True, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, self.principals_path)
        except OSError as exc:
            if tmp is not None:
                with contextlib.suppress(OSError):
                    tmp.unlink()
            raise GofileError("FILESYSTEM_ERROR", f"Cannot write principal store: {exc}") from None

    def add_principal(self, subject: str, role: str) -> dict[str, str]:
        if not subject or role not in ROLES:
            raise GofileError("INVALID_INPUT", f"Unknown role or empty subject: {role!r}")
        token = secrets.token_urlsafe(32)
        principal = Principal(
            subject=subject, role=role, token_sha256=hashlib.sha256(token.encode()).hexdigest()
        )
        with self._lock, _writer_lock(self._lock_path):
            principals = self._read_store()
            if subject in principals:
                raise GofileError("COLLISION", f"Principal already exists: {subject}")
            principals[subject] = principal
            self._write_store(principals)
            try:
                self.audit.append(subject, "principal.create", role=role)
            except BaseException:
                # The token was never handed out, and there is no removal API, so a
                # principal whose creation record failed must not stay behind: undo it
                # under the same lock and let the caller retry. A failed undo is
                # suppressed so the original reason stays the one that is reported.
                del principals[subject]
                with contextlib.suppress(GofileError):
                    self._write_store(principals)
                raise
        return {"subject": subject, "role": role, "token": token}

    def authenticate(self, token: str) -> Principal:
        if not isinstance(token, str):
            raise GofileError("AUTH_REQUIRED", "Invalid control-plane token")
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self._lock:
            principals = self._read_store()
        for principal in principals.values():
            if secrets.compare_digest(principal.token_sha256, digest):
                return principal
        raise GofileError("AUTH_REQUIRED", "Invalid control-plane token")

    def authorize(self, principal: Principal, permission: str) -> None:
        if permission not in ROLES[principal.role]:
            raise GofileError(
                "AUTH_REQUIRED",
                f"Role {principal.role!r} lacks permission {permission!r}",
            )

    def run(self, token: str, permission: str, action: str, **details: Any) -> dict[str, Any]:
        principal = self.authenticate(token)
        self.authorize(principal, permission)
        self.audit.append(principal.subject, action, permission=permission, **details)
        return {"ok": True, "subject": principal.subject, "role": principal.role, "action": action}
