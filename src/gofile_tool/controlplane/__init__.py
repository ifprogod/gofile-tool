"""Team control plane: RBAC, append-only audit records, and JSON persistence."""

from __future__ import annotations

import contextlib as contextlib
import hashlib as hashlib
import json as json
import os as os
import secrets as secrets
import tempfile as tempfile
import threading as threading
from dataclasses import dataclass
from pathlib import Path as Path
from typing import Any as Any
from typing import Callable
from typing import Mapping as Mapping
from typing import Optional as Optional

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.locks import lock_file as lock_file

from .audit import _LOCK_TIMEOUT as _LOCK_TIMEOUT
from .audit import _SHA256_HEX as _SHA256_HEX
from .audit import _TAIL_WINDOW as _TAIL_WINDOW
from .audit import AuditLog as AuditLog
from .audit import _writer_lock as _writer_lock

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


@dataclass(frozen=True)
class Principal:
    """One control-plane subject with a role and a stored token digest."""

    subject: str
    role: str
    token_sha256: str


class ControlPlane:
    """Durable RBAC registry (token hashes on disk) with a hash-chained audit trail.

    Principals live in a `0600` JSON store next to the audit log: a token issued by one process
    authenticates in the next, and a subject cannot be created twice.
    """

    def __init__(
        self,
        audit_path: str | os.PathLike[str],
        principals_path: Optional[str | os.PathLike[str]] = None,
        *,
        audit_signing_key: Optional[str] = None,
        audit_signing_key_loader: Optional[Callable[[], Optional[str]]] = None,
    ) -> None:
        self.audit = AuditLog(
            audit_path,
            signing_key=audit_signing_key,
            key_loader=audit_signing_key_loader,
        )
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
        """Create a principal and return its subject, role, and one-time token."""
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
                # A principal whose creation record failed must not stay behind: its token was never
                # handed out and there is no removal API. Undo it under the same lock so the caller
                # can retry; a failed undo is suppressed so the original reason is reported.
                del principals[subject]
                with contextlib.suppress(GofileError):
                    self._write_store(principals)
                raise
        return {"subject": subject, "role": role, "token": token}

    def authenticate(self, token: str) -> Principal:
        """Return the principal whose stored digest matches `token`."""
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
        """Raise `AUTH_REQUIRED` unless the principal's role grants `permission`."""
        if permission not in ROLES[principal.role]:
            raise GofileError(
                "AUTH_REQUIRED",
                f"Role {principal.role!r} lacks permission {permission!r}",
            )

    def run(self, token: str, permission: str, action: str, **details: Any) -> dict[str, Any]:
        """Authenticate, authorize, record the action, and return its result."""
        principal = self.authenticate(token)
        self.authorize(principal, permission)
        self.audit.append(principal.subject, action, permission=permission, **details)
        return {"ok": True, "subject": principal.subject, "role": principal.role, "action": action}
