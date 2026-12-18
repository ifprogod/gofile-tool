"""Whole-file envelope transforms with atomic publication."""

from __future__ import annotations

import contextlib
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any, BinaryIO, Callable

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.publish import link_noreplace

from .stream import decrypt_stream, encrypt_stream, read_header


def _temporary_output(destination: Path) -> tuple[int, Path]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
    )
    os.fchmod(descriptor, 0o600)
    return descriptor, Path(name)


def _publish_output(temporary: Path, destination: Path) -> None:
    if destination.is_symlink():
        raise GofileError("UNSAFE_PATH", f"Refusing to replace symbolic link: {destination}")
    try:
        link_noreplace(temporary, destination)
    except FileExistsError:
        raise GofileError("COLLISION", f"Output file already exists: {destination}") from None
    with contextlib.suppress(FileNotFoundError):
        temporary.unlink()


def _run_file_transform(
    source: Path,
    destination: Path,
    transform: Callable[[BinaryIO, BinaryIO], dict[str, Any]],
) -> dict[str, Any]:
    if destination.is_symlink():
        raise GofileError("UNSAFE_PATH", f"Refusing to replace symbolic link: {destination}")
    descriptor, temporary = _temporary_output(destination)
    try:
        with open(source, "rb") as reader, os.fdopen(descriptor, "wb") as writer:
            result = transform(reader, writer)
            writer.flush()
            os.fsync(writer.fileno())
        _publish_output(temporary, destination)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()
        raise
    return result


def encrypt_file(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    passphrases: Iterable[str] = (),
    recipient_pubkeys: Iterable[str] = (),
    kdf: str = "argon2id",
) -> dict[str, Any]:
    """Encrypt `source` into a `GFTENC03` envelope at `destination`."""
    src = Path(source)
    dst = Path(destination)
    if dst.exists():
        raise GofileError("COLLISION", f"Output file already exists: {dst}")

    def transform(reader: BinaryIO, writer: BinaryIO) -> dict[str, Any]:
        """Encrypt the open reader into the open writer."""
        return encrypt_stream(
            reader,
            writer,
            passphrases=passphrases,
            recipient_pubkeys=recipient_pubkeys,
            kdf=kdf,
        )

    return _run_file_transform(src, dst, transform)


def decrypt_file(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    passphrase: str | None = None,
    private_key: str | None = None,
) -> dict[str, Any]:
    """Decrypt the `GFTENC03` envelope at `source` into `destination`."""
    src = Path(source)
    dst = Path(destination)
    if dst.exists():
        raise GofileError("COLLISION", f"Output file already exists: {dst}")

    def transform(reader: BinaryIO, writer: BinaryIO) -> dict[str, Any]:
        """Decrypt the open reader into the open writer."""
        return decrypt_stream(reader, writer, passphrase=passphrase, private_key=private_key)

    return _run_file_transform(src, dst, transform)


def inspect_envelope(source: str | os.PathLike[str]) -> dict[str, Any]:
    """Return the envelope version, cipher, KDF, and recipient summary without decrypting."""
    with open(source, "rb") as reader:
        header, _nonce_prefix, _aad = read_header(reader)
    return {
        "version": header["version"],
        "cipher": header.get("cipher"),
        "kdf": header.get("kdf"),
        "recipient_count": len(header["recipients"]),
        "recipient_types": sorted(
            {str(entry.get("type")) for entry in header["recipients"] if isinstance(entry, dict)}
        ),
    }
