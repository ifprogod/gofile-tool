"""Signed upload-plan tokens binding one dry-run plan to one execution.

Threat model: the local tree changes between ``--dry-run --sign-plan`` and the real
run. A symmetric HMAC-SHA256 over the canonical plan, keyed by a per-machine secret
file (mode 0600), proves the execution still matches the approved plan. Standard
library only: no crypto extra, no network, no third-party auditor (asymmetric
signing belongs to the audit-log feature, where an external verifier exists).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import stat
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from gofile_tool import __version__
from gofile_tool.errors import GofileError
from gofile_tool.process_hardening import lock_memory, unlock_memory, zeroize

TOKEN_PREFIX = "gftplan1"  # nosec B105  # public format marker, not a credential
DEFAULT_TTL_SECONDS = 3600
KEY_BYTES = 32
MAX_KEY_BYTES = 4096
MAX_TOKEN_BYTES = 8192


def _config_dir() -> Path:
    """Return ``~/.config/gofile-tool`` (or the XDG equivalent)."""
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
    return base / "gofile-tool"


def key_path() -> Path:
    """Return the plan-signing secret path inside the user config directory."""
    return _config_dir() / "plan-signing.key"


def _read_key(path: Path) -> bytearray:
    if path.is_symlink():
        raise GofileError("INVALID_INPUT", "Plan signing key path must not be a symlink")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        metadata = os.fstat(fd)
        if not stat.S_ISREG(metadata.st_mode) or not KEY_BYTES <= metadata.st_size <= MAX_KEY_BYTES:
            raise GofileError("INVALID_INPUT", "Plan signing key file is not a valid key")
        # A group- or world-readable signing key lets any local account forge
        # plan tokens and bypass the stale-plan guard; fail closed until the
        # permissions are restricted (the file is created 0600).
        if metadata.st_mode & 0o077:
            raise GofileError(
                "INVALID_INPUT",
                f"Plan signing key must not be accessible by group or others: {path} "
                f"(fix with: chmod 600 {path})",
            )
        with os.fdopen(fd, "rb", closefd=False) as stream:
            return bytearray(stream.read(MAX_KEY_BYTES))
    finally:
        os.close(fd)


def _create_key(path: Path) -> bytearray:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    payload = secrets.token_bytes(KEY_BYTES)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return _read_key(path)  # lost a create race; use the winner's key
    try:
        os.write(fd, payload)
    finally:
        os.close(fd)
    return bytearray(payload)


def _load_secret() -> bytearray:
    """Load the per-machine HMAC secret, creating it on first use (mode 0600)."""
    path = key_path()
    if path.exists():
        return _read_key(path)
    return _create_key(path)


def compute_plan_hash(plan: Mapping[str, Any]) -> str:
    """Return the stable SHA-256 of the canonical JSON form of `plan`."""
    canonical = json.dumps(
        plan, sort_keys=True, ensure_ascii=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def sign_plan_token(
    plan_hash: str, *, ttl_seconds: int = DEFAULT_TTL_SECONDS, now: int | None = None
) -> str:
    """Sign `plan_hash` into a ``gftplan1`` token valid for `ttl_seconds`."""
    if ttl_seconds < 1:
        raise GofileError("INVALID_INPUT", "Plan token TTL must be a positive number of seconds")
    issued = int(time.time() if now is None else now)
    payload = {
        "expires_at": issued + ttl_seconds,
        "issued_at": issued,
        "plan_hash": plan_hash,
        "tool_version": __version__,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    secret = _load_secret()
    try:
        lock_memory(secret)
        signature = hmac.new(bytes(secret), raw, hashlib.sha256).digest()
    finally:
        unlock_memory(secret)
        zeroize(secret)
    return f"{TOKEN_PREFIX}.{_b64u_encode(raw)}.{_b64u_encode(signature)}"


def _malformed(detail: str) -> GofileError:
    return GofileError("INVALID_INPUT", f"Malformed plan token: {detail}")


def verify_plan_token(
    token: str, plan: Mapping[str, Any], *, now: int | None = None
) -> dict[str, Any]:
    """Verify `token` against the fresh `plan`; raise INVALID_INPUT when it does not fit.

    Checks, in order: shape, signature, expiry, tool version, and finally that the
    canonical plan hash still matches (a stale tree fails here).
    """
    if not isinstance(token, str) or len(token) > MAX_TOKEN_BYTES:
        raise _malformed("unsupported token")
    prefix, raw_part, sig_part = token.split(".", 2) if token.count(".") == 2 else ("", "", "")
    if prefix != TOKEN_PREFIX or not raw_part or not sig_part:
        raise _malformed("expected gftplan1.<payload>.<signature>")
    try:
        raw = _b64u_decode(raw_part)
        provided = _b64u_decode(sig_part)
    except (ValueError, TypeError):
        raise _malformed("invalid base64url encoding") from None
    secret = _load_secret()
    try:
        lock_memory(secret)
        expected = hmac.new(bytes(secret), raw, hashlib.sha256).digest()
    finally:
        unlock_memory(secret)
        zeroize(secret)
    if not hmac.compare_digest(provided, expected):
        raise GofileError(
            "INVALID_INPUT", "Plan token signature mismatch; re-run --dry-run --sign-plan"
        )
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise _malformed("payload is not JSON") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("plan_hash"), str):
        raise _malformed("payload must carry a plan_hash")
    current = int(time.time() if now is None else now)
    expires_at = payload.get("expires_at")
    if not isinstance(expires_at, int) or current > expires_at:
        raise GofileError(
            "INVALID_INPUT", "Plan token expired; sign a fresh plan with --dry-run --sign-plan"
        )
    if payload.get("tool_version") != __version__:
        raise GofileError(
            "INVALID_INPUT",
            "Plan token was issued by a different gofile-tool version; re-sign the plan",
        )
    if not hmac.compare_digest(str(payload["plan_hash"]), compute_plan_hash(plan)):
        raise GofileError(
            "INVALID_INPUT",
            "Plan is stale: the source tree changed after the plan was signed; "
            "re-run --dry-run --sign-plan and review the new plan",
        )
    return payload
