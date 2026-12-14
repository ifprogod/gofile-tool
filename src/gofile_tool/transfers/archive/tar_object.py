"""Hardened tar object extraction into one destination directory."""

import contextlib
import errno
import os
import secrets
import stat
import tarfile
from functools import partial
from pathlib import Path
from typing import Callable, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.publish import link_noreplace

from .sync_batch import batch_syncer
from .tar_safety import (
    _DIRFD_SUPPORTED,
    DEFAULT_MAX_MEMBER_BYTES,
    DEFAULT_MAX_MEMBERS,
    DEFAULT_MAX_TOTAL_BYTES,
    _safe_extracted_mode,
    _safe_tar_member_rel,
)

# Finished members are synced in batches of this many files and only then published under their
# final names, so no published name ever refers to unsynced data.
FSYNC_BATCH_MEMBERS = 64

# `(open temporary fd, publish it under its final name, remove the temporary file, member key)`.
_PendingMember = tuple[int, Callable[[], None], Callable[[], None], str]


def _extract_tar_object(
    tf: tarfile.TarFile,
    dest: Path,
    *,
    overwrite: bool,
    max_members: int = DEFAULT_MAX_MEMBERS,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
) -> list[str]:
    """Extract regular files and directories with path, link, and resource limits.

    On POSIX the destination is pinned with directory file descriptors and each component is opened
    with `O_NOFOLLOW`, so archive-controlled names cannot escape through a pre-existing symlink or a
    symlink swap race. File members are written to temporary files, synced `FSYNC_BATCH_MEMBERS` at
    a time, and only then published, so a member that collides leaves the rest of its batch
    unpublished. `batch_syncer` chooses how a batch is synced.
    """
    use_dirfd = _DIRFD_SUPPORTED
    root_fd = -1
    dir_fds: dict[Path, int] = {}
    if use_dirfd:
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            root_fd = os.open(dest, flags)
        except OSError:
            use_dirfd = False
        else:
            dir_fds[Path()] = root_fd

    def ensure_dir(rel_dir: Path) -> int:
        """Return a pinned descriptor for `rel_dir`, creating it when needed."""
        cached = dir_fds.get(rel_dir)
        if cached is not None:
            return cached
        parent_fd = ensure_dir(rel_dir.parent)
        name = rel_dir.name
        try:
            os.mkdir(name, 0o700, dir_fd=parent_fd)
        except FileExistsError:
            pass
        except OSError as exc:
            raise GofileError(
                "INVALID_INPUT", f"Cannot create directory {rel_dir}: {exc}"
            ) from None
        try:
            fd = open_with_headroom(
                lambda: os.open(
                    name,
                    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                    dir_fd=parent_fd,
                )
            )
        except OSError:
            raise GofileError(
                "INVALID_INPUT", f"Symlink or non-directory target blocked: {rel_dir}"
            ) from None
        dir_fds[rel_dir] = fd
        return fd

    def stat_target(parent_fd: int, name: str) -> Optional[os.stat_result]:
        """Return the status of `name` under `parent_fd`, or `None` when it is absent."""
        try:
            return os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise GofileError("INVALID_INPUT", f"Cannot inspect extraction target: {exc}") from None

    def publish_file(parent_fd: int, name: str, tmp_name: str, rel: Path) -> None:
        """Publish the temporary file as `name`, refusing symlinks and collisions."""
        existing = stat_target(parent_fd, name)
        if existing is not None and stat.S_ISLNK(existing.st_mode):
            raise GofileError("INVALID_INPUT", f"Symlink target blocked: {rel}")
        if existing is not None and not overwrite:
            raise GofileError("COLLISION", f"Extraction target already exists: {dest / rel}")
        if overwrite:
            try:
                os.rename(tmp_name, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            except OSError as exc:
                raise GofileError("INVALID_INPUT", f"Cannot publish {rel}: {exc}") from None
            return
        try:
            link_noreplace(tmp_name, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        except FileExistsError:
            raise GofileError(
                "COLLISION", f"Extraction target already exists: {dest / rel}"
            ) from None
        except OSError as exc:
            raise GofileError("INVALID_INPUT", f"Cannot publish {rel}: {exc}") from None
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp_name, dir_fd=parent_fd)

    extracted: list[str] = []
    pending: list[_PendingMember] = []

    def publish_portable(temporary: Path, target: Path, overwrite: bool) -> None:
        """Publish a finished temporary file by path (portable fallback)."""
        if overwrite:
            os.replace(temporary, target)
            return
        try:
            link_noreplace(temporary, target)
        except FileExistsError:
            raise GofileError("COLLISION", f"Extraction target already exists: {target}") from None
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()

    def discard_temporary_at(parent_fd: int, tmp_name: str) -> None:
        """Remove one temporary file under `parent_fd`, ignoring a missing or unreadable entry."""
        with contextlib.suppress(OSError):
            os.unlink(tmp_name, dir_fd=parent_fd)

    def discard_temporary(temporary: Path) -> None:
        """Remove one temporary file by path, ignoring a missing or unreadable entry."""
        with contextlib.suppress(OSError):
            temporary.unlink()

    sync_batch = batch_syncer()

    def publish_pending() -> None:
        """Sync every finished temporary file in the batch, then publish them in arrival order."""
        batch = list(pending)
        pending.clear()
        published = len(extracted)
        try:
            sync_batch([fd for fd, _, _, _ in batch])
            for fd, publish, _, rel_key in batch:
                with contextlib.suppress(OSError):
                    os.close(fd)
                publish()
                extracted.append(rel_key)
        except BaseException:
            # Everything from the first unpublished member on is removed, so a failed batch
            # leaves neither descriptors nor temporary files behind.
            for fd, _, discard, _ in batch[len(extracted) - published :]:
                with contextlib.suppress(OSError):
                    os.close(fd)
                discard()
            raise

    def discard_pending() -> None:
        """Close and remove every temporary file that was not published."""
        while pending:
            fd, _, discard, _ = pending.pop()
            with contextlib.suppress(OSError):
                os.close(fd)
            discard()

    def open_with_headroom(opener: Callable[[], int]) -> int:
        """Open one descriptor, publishing the pending batch first at the descriptor limit.

        A batch keeps its temporary files open, so a tree that already holds nearly every
        descriptor must not fail only because one more is needed.
        """
        try:
            return opener()
        except OSError as exc:
            if exc.errno not in (errno.EMFILE, errno.ENFILE) or not pending:
                raise
        publish_pending()
        return opener()

    seen: set[str] = set()
    total_bytes = 0
    member_count = 0
    try:
        for member in tf:
            member_count += 1
            if member_count > max_members:
                raise GofileError("LIMIT_EXCEEDED", f"Archive exceeds member limit ({max_members})")
            if (
                member.issym()
                or member.islnk()
                or member.ischr()
                or member.isblk()
                or member.isfifo()
                or member.isdev()
            ):
                raise GofileError(
                    "INVALID_INPUT",
                    f"Special or link tar member rejected for security: {member.name!r}",
                )
            rel = _safe_tar_member_rel(member.name)
            rel_key = rel.as_posix()
            if rel_key in seen:
                raise GofileError("INVALID_INPUT", f"Duplicate tar member rejected: {rel_key!r}")
            seen.add(rel_key)
            if not member.isdir() and not member.isfile():
                raise GofileError("INVALID_INPUT", f"Unsupported tar member type: {member.name!r}")
            if member.isfile():
                if member.size < 0 or member.size > max_member_bytes:
                    raise GofileError(
                        "LIMIT_EXCEEDED",
                        f"Tar member {rel_key!r} exceeds per-file limit ({max_member_bytes})",
                    )
                total_bytes += member.size
                if total_bytes > max_total_bytes:
                    raise GofileError(
                        "LIMIT_EXCEEDED",
                        f"Archive exceeds total extraction limit ({max_total_bytes})",
                    )

            if use_dirfd:
                parent_fd = ensure_dir(rel.parent)
                name = rel.name
                if member.isdir():
                    current = stat_target(parent_fd, name)
                    if current is not None:
                        if stat.S_ISLNK(current.st_mode):
                            raise GofileError("INVALID_INPUT", f"Symlink target blocked: {rel}")
                        if not stat.S_ISDIR(current.st_mode):
                            raise GofileError(
                                "INVALID_INPUT", f"Directory target is not a directory: {rel}"
                            )
                        ensure_dir(rel)
                    else:
                        os.mkdir(name, 0o700, dir_fd=parent_fd)
                        ensure_dir(rel)
                    continue
                tmp_name = f".{name}.gft-{secrets.token_hex(8)}.part"
                try:
                    fd = open_with_headroom(
                        lambda: os.open(
                            tmp_name,
                            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                            0o600,
                            dir_fd=parent_fd,
                        )
                    )
                except OSError as exc:
                    raise GofileError("INVALID_INPUT", f"Cannot create {rel}: {exc}") from None
                try:
                    reader = tf.extractfile(member)
                    if reader is None:
                        raise GofileError("SCHEMA_ERROR", f"Unreadable tar member: {member.name!r}")
                    reader_stream = reader
                    # The descriptor stays open until the batch is synced, so the data that is
                    # published is the data that was written here.
                    with reader_stream, os.fdopen(fd, "wb", closefd=False) as out_fh:
                        written = 0
                        for chunk in iter(lambda: reader_stream.read(1 << 20), b""):
                            written += len(chunk)
                            if written > member.size:
                                raise GofileError(
                                    "INTEGRITY_ERROR",
                                    f"Tar member {member.name!r} exceeded header size",
                                )
                            out_fh.write(chunk)
                        out_fh.flush()
                        os.fchmod(fd, _safe_extracted_mode(member.mode))
                except BaseException:
                    with contextlib.suppress(OSError):
                        os.close(fd)
                    discard_temporary_at(parent_fd, tmp_name)
                    raise
                pending.append(
                    (
                        fd,
                        partial(publish_file, parent_fd, name, tmp_name, rel),
                        partial(discard_temporary_at, parent_fd, tmp_name),
                        rel_key,
                    )
                )
                if len(pending) >= FSYNC_BATCH_MEMBERS:
                    publish_pending()
                continue

            # Portable fallback (Windows or restricted POSIX): resolved-path checks.
            raw_target = dest / rel
            if raw_target.is_symlink():
                raise GofileError("INVALID_INPUT", f"Symlink target blocked: {raw_target}")
            target = raw_target.resolve()
            try:
                target.relative_to(dest)
            except ValueError:
                raise GofileError(
                    "INVALID_INPUT", f"Tar member escapes destination: {member.name!r}"
                ) from None
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True, mode=0o700)
                continue
            if target.exists() and not overwrite:
                raise GofileError("COLLISION", f"Extraction target already exists: {target}")
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            reader = tf.extractfile(member)
            if reader is None:
                raise GofileError("SCHEMA_ERROR", f"Unreadable tar member: {member.name!r}")
            temporary = target.with_name(f".{target.name}.gft-{secrets.token_hex(8)}.part")
            fd = open_with_headroom(
                lambda: os.open(
                    temporary,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                    0o600,
                )
            )
            try:
                # As above, the descriptor stays open until the batch is synced.
                with reader, os.fdopen(fd, "wb", closefd=False) as out_fh:
                    written = 0
                    for chunk in iter(lambda: reader.read(1 << 20), b""):
                        written += len(chunk)
                        if written > member.size:
                            raise GofileError(
                                "INTEGRITY_ERROR",
                                f"Tar member {member.name!r} exceeded header size",
                            )
                        out_fh.write(chunk)
                    out_fh.flush()
                os.chmod(temporary, _safe_extracted_mode(member.mode))
            except BaseException:
                with contextlib.suppress(OSError):
                    os.close(fd)
                discard_temporary(temporary)
                raise
            pending.append(
                (
                    fd,
                    partial(publish_portable, temporary, target, overwrite),
                    partial(discard_temporary, temporary),
                    rel_key,
                )
            )
            if len(pending) >= FSYNC_BATCH_MEMBERS:
                publish_pending()
        publish_pending()
    except BaseException:
        discard_pending()
        raise
    finally:
        for fd in set(dir_fds.values()):
            with contextlib.suppress(OSError):
                os.close(fd)
    return extracted
