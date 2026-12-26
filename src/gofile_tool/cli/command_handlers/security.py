"""Key generation, manifest signing, and signature verification handlers."""

import contextlib
import json
import os
import tempfile
from argparse import Namespace
from pathlib import Path
from typing import Any, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.publish import link_noreplace


def _atomic_write_json(path: Path, payload: Any, *, overwrite: bool) -> None:
    """Write JSON through a 0600 temporary file in the destination directory.

    The file is fsynced and then published atomically with no-clobber hard-link semantics or
    `os.replace`, so a private key never inherits a loose mode from an older destination.
    """
    dst = Path(os.path.abspath(path.expanduser()))
    if dst.is_symlink():
        raise GofileError("UNSAFE_PATH", f"Refusing to replace a symbolic link: {dst}")
    if dst.exists() and not overwrite:
        raise GofileError("COLLISION", f"Output file already exists: {dst}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=dst.parent)
    tmp = Path(temporary)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(tmp, dst)
        else:
            try:
                link_noreplace(tmp, dst)
            except FileExistsError:
                raise GofileError("COLLISION", f"Output file already exists: {dst}") from None
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()
        if os.name == "posix":
            dir_fd = os.open(dst.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    finally:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()


def _env_secret(env_name: Optional[str], flag_label: str) -> Optional[str]:
    if not env_name:
        return None
    val = os.environ.get(env_name)
    if not val or not val.strip():
        raise GofileError(
            "INVALID_INPUT", f"{flag_label} {env_name} is not set or empty in environment"
        )
    return val.strip()


def run_keygen_command(args: Namespace) -> dict[str, Any]:
    """Generate an `x25519` encryption keypair or `ed25519` signing keypair."""
    if bool(getattr(args, "audit", False)):
        return _keygen_audit_signing_key(args)
    alg = getattr(args, "key_type", "x25519")
    if alg == "ed25519":
        from gofile_tool.transfers.signing import generate_ed25519_keypair

        kp = generate_ed25519_keypair()
    else:
        from gofile_tool.transfers.crypto import generate_x25519_keypair

        kp = generate_x25519_keypair()
    if args.out and args.out != ".":
        dst = Path(os.path.abspath(Path(args.out).expanduser()))
        force = bool(getattr(args, "force", False))
        if dst.exists() and not force:
            raise GofileError("COLLISION", f"Key output file already exists: {dst}")
        _atomic_write_json(dst, kp, overwrite=force)
        return {
            "ok": True,
            "algorithm": kp["algorithm"],
            "public_key": kp["public_key"],
            "saved_to": str(dst),
        }
    return {"ok": True, **kp}


def _keygen_audit_signing_key(args: Namespace) -> dict[str, Any]:
    """Write an Ed25519 audit-signing keypair to the config directory (mode 0600)."""
    import stat as stat_module

    from gofile_tool.controlplane.audit import DEFAULT_AUDIT_LOG, _writer_lock, audit_key_path
    from gofile_tool.transfers.signing import generate_ed25519_keypair

    kp = generate_ed25519_keypair()
    path = audit_key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    force = bool(getattr(args, "force", False))
    warnings: list[str] = []

    def _write_key() -> None:
        payload = json.dumps(kp, sort_keys=True, separators=(",", ":")) + "\n"
        fd = os.open(
            path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as exc:
            raise GofileError(
                "FILESYSTEM_ERROR", f"Cannot write audit signing key: {exc}"
            ) from None
        os.chmod(path, 0o600)
        mode = stat_module.S_IMODE(os.stat(path).st_mode)
        if mode != 0o600:
            raise GofileError(
                "FILESYSTEM_ERROR", f"Audit signing key must be mode 0600, got {oct(mode)}"
            )

    if path.exists() or path.is_symlink():
        if not force:
            raise GofileError("COLLISION", f"Audit signing key already exists: {path}")
        if path.is_symlink():
            raise GofileError(
                "UNSAFE_PATH", f"Audit signing key path must not be a symlink: {path}"
            )
        # Rotating while signed records exist would strand them: `audit-verify
        # --verify-pubkey` checks the whole log against a single key, so a
        # mixed-signature log verifies with neither. Refuse until the operator
        # archives (or verifies and removes) the existing log.
        #
        # The check and the replacement run under the same sidecar lock
        # `AuditLog.append` takes, so either an append lands first (and the
        # non-empty check refuses rotation) or rotation completes first (and
        # the next append's `key_loader` reads the new key).
        # `is_file()` already swallows stat errors (missing/unreadable → False).
        log = DEFAULT_AUDIT_LOG
        with _writer_lock(log.with_name(log.name + ".lock")):
            has_records = log.is_file() and log.stat().st_size > 0
            if has_records:
                raise GofileError(
                    "COLLISION",
                    f"Refusing to replace the audit signing key while {log} holds "
                    "signed records; verify or archive the log first, then retry. "
                    "Custom --audit-log files are not checked here: archive them "
                    "as well before rotating",
                )
            _write_key()
        warnings.append(
            "Only the default audit log was checked for signed records; "
            "archive any custom --audit-log files before rotating the signing key"
        )
    else:
        _write_key()
    # The private key stays on disk only; the envelope returns the public half.
    return {
        "ok": True,
        "algorithm": kp["algorithm"],
        "public_key": kp["public_key"],
        "saved_to": str(path),
        **({"warnings": warnings} if warnings else {}),
    }


def _read_manifest(path: Path, command: str) -> dict[str, Any]:
    """Load a UTF-8 JSON manifest, naming the real problem instead of a codec error."""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise GofileError(
            "INVALID_INPUT",
            f"{command} expects a UTF-8 JSON manifest; {path} is not UTF-8 text "
            "(sign `gft pack`/`gft archive` manifests, or wrap the file in one)",
        ) from None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as cause:
        raise GofileError(
            "SCHEMA_ERROR",
            f"Manifest is not valid JSON ({cause.msg} at line {cause.lineno} column {cause.colno})",
        ) from None
    if not isinstance(payload, dict):
        raise GofileError("SCHEMA_ERROR", "Manifest root must be a JSON object")
    return payload


def run_sign_command(args: Namespace) -> dict[str, Any]:
    """Sign a JSON manifest file in place (or to `-o`) with an Ed25519 private key."""
    from gofile_tool.transfers.signing import sign_manifest

    priv = _env_secret(getattr(args, "sign_key_env", None), "--sign-key-env")
    if not priv:
        raise GofileError("INVALID_INPUT", "sign requires --sign-key-env ENV_VAR")
    src = Path(args.target).resolve()
    if not src.is_file():
        raise GofileError("NOT_FOUND", f"Manifest file not found: {src}")
    payload = _read_manifest(src, "sign")
    signed = sign_manifest(payload, priv)
    dst = Path(args.out).resolve() if args.out and args.out != "." else src
    # In-place signing is the default; a separate -o target needs --force to replace an existing
    # file (same rule as keygen).
    if dst != src and dst.exists() and not bool(getattr(args, "force", False)):
        raise GofileError(
            "COLLISION", f"Signed manifest output already exists: {dst}; pass --force to replace it"
        )
    dst.write_text(json.dumps(signed, indent=2), encoding="utf-8")
    return {
        "ok": True,
        "path": str(dst),
        "public_key": signed["gft_signature"]["public_key"],
    }


def run_verify_sig_command(args: Namespace) -> dict[str, Any]:
    """Verify an Ed25519-signed JSON manifest file against `--verify-pubkey`."""
    from gofile_tool.transfers.signing import verify_manifest

    pub = getattr(args, "verify_pubkey", None)
    if not pub:
        raise GofileError("INVALID_INPUT", "verify-sig requires --verify-pubkey HEX")
    src = Path(args.target).resolve()
    if not src.is_file():
        raise GofileError("NOT_FOUND", f"Manifest file not found: {src}")
    payload = _read_manifest(src, "verify-sig")
    res = verify_manifest(payload, pub)
    return {"ok": True, "path": str(src), **res}
