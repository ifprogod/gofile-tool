"""Single-stream directory archive upload (`archive-upload`), hardened extraction (`archive-download`),
Zstandard (`.tar.zst`) streaming compression, and O(1) HTTP Range single-member extraction (`.gftidx`).
"""

import contextlib
import gzip
import hashlib
import importlib
import json
import lzma
import os
import secrets
import stat
import tarfile
import tempfile
import time
import zlib
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import (
    component,
    printable_name,
    safe_destination,
    trusted_download_url,
)
from gofile_tool.filesystem.source import open_source
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.crypto import ENCRYPTED_SUFFIX, decrypt_file, encrypt_file
from gofile_tool.transfers.fetch import FetchState, fetch_with_retries, transient_status_error
from gofile_tool.transfers.pack import (
    MANIFEST_SUFFIX,
    _can_stream_directly,
    _upload_raw_buffer,
    pack_upload,
)
from gofile_tool.transfers.upload_plan import plan_upload

INDEX_SUFFIX = ".gftidx.json"
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
SUPPORTED_COMPRESSIONS = ("gz", "zst", "xz", "none")


def _zstd_module() -> Any:
    try:
        return importlib.import_module("zstandard")
    except ImportError:
        raise GofileError(
            "INVALID_INPUT",
            "Zstandard archives (.tar.zst) require `pip install 'gofile-tool[zstd]'`",
        ) from None


def _safe_tar_member_rel(name: str) -> Path:
    if not name or "\0" in name or name.startswith("/") or name.startswith("\\"):
        raise GofileError("INVALID_INPUT", f"Unsafe tar member path rejected: {name!r}")
    posix = PurePosixPath(name)
    parts: list[str] = []
    for part in posix.parts:
        if part == "..":
            raise GofileError("INVALID_INPUT", f"Tar path traversal rejected: {name!r}")
        parts.append(component(part))
    if not parts:
        raise GofileError("INVALID_INPUT", f"Empty tar member path rejected: {name!r}")
    return Path(*parts)


DEFAULT_MAX_MEMBERS = 100_000
DEFAULT_MAX_TOTAL_BYTES = 64 * 1024**3
DEFAULT_MAX_MEMBER_BYTES = 16 * 1024**3
_DIRFD_SUPPORTED = (
    os.open in os.supports_dir_fd
    and os.mkdir in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.unlink in os.supports_dir_fd
    and os.link in os.supports_dir_fd
    and os.rename in os.supports_dir_fd
)


def _safe_extracted_mode(mode: int, *, directory: bool = False) -> int:
    """Owner-only file modes; preserve execute intent without setuid/setgid bits."""
    if directory:
        return 0o700
    return 0o700 if mode & 0o111 else 0o600


def _extract_tar_object(
    tf: tarfile.TarFile,
    dest: Path,
    *,
    overwrite: bool,
    max_members: int = DEFAULT_MAX_MEMBERS,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
) -> list[str]:
    """Extract regular files/directories with path, link, and resource limits.

    On POSIX the destination is pinned with directory file descriptors and each
    component is opened with ``O_NOFOLLOW``.  Archive-controlled names therefore
    cannot escape through a pre-existing symlink or a symlink swap race.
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
            fd = os.open(
                name,
                os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                dir_fd=parent_fd,
            )
        except OSError:
            raise GofileError(
                "INVALID_INPUT", f"Symlink or non-directory target blocked: {rel_dir}"
            ) from None
        dir_fds[rel_dir] = fd
        return fd

    def stat_target(parent_fd: int, name: str) -> Optional[os.stat_result]:
        try:
            return os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise GofileError("INVALID_INPUT", f"Cannot inspect extraction target: {exc}") from None

    def publish_file(parent_fd: int, name: str, tmp_name: str, rel: Path) -> None:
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
            os.link(
                tmp_name,
                name,
                src_dir_fd=parent_fd,
                dst_dir_fd=parent_fd,
                follow_symlinks=False,
            )
        except FileExistsError:
            raise GofileError(
                "COLLISION", f"Extraction target already exists: {dest / rel}"
            ) from None
        except OSError as exc:
            raise GofileError("INVALID_INPUT", f"Cannot publish {rel}: {exc}") from None
        os.unlink(tmp_name, dir_fd=parent_fd)

    extracted: list[str] = []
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
                    fd = os.open(
                        tmp_name,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                        0o600,
                        dir_fd=parent_fd,
                    )
                except OSError as exc:
                    raise GofileError("INVALID_INPUT", f"Cannot create {rel}: {exc}") from None
                try:
                    reader = tf.extractfile(member)
                    if reader is None:
                        raise GofileError("SCHEMA_ERROR", f"Unreadable tar member: {member.name!r}")
                    reader_stream = reader
                    with reader_stream, os.fdopen(fd, "wb") as out_fh:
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
                        os.fsync(out_fh.fileno())
                        os.fchmod(out_fh.fileno(), _safe_extracted_mode(member.mode))
                    publish_file(parent_fd, name, tmp_name, rel)
                except BaseException:
                    with contextlib.suppress(OSError):
                        os.unlink(tmp_name, dir_fd=parent_fd)
                    raise
                extracted.append(rel_key)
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
            try:
                with reader, open(temporary, "xb") as out_fh:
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
                    os.fsync(out_fh.fileno())
                os.chmod(temporary, _safe_extracted_mode(member.mode))
                if overwrite:
                    os.replace(temporary, target)
                else:
                    try:
                        os.link(temporary, target, follow_symlinks=False)
                    except FileExistsError:
                        raise GofileError(
                            "COLLISION", f"Extraction target already exists: {target}"
                        ) from None
                    temporary.unlink()
            except BaseException:
                with contextlib.suppress(OSError):
                    temporary.unlink()
                raise
            extracted.append(rel_key)
    finally:
        for fd in set(dir_fds.values()):
            with contextlib.suppress(OSError):
                os.close(fd)
    return extracted


class SafeTarExtractor:
    """Hardened tar extractor blocking Zip-Slip, symlinks, hardlinks, FIFOs, and setuid bits."""

    @staticmethod
    def extract_all(
        tar_path: Path,
        dest_root: Path,
        *,
        overwrite: bool = False,
        max_members: int = DEFAULT_MAX_MEMBERS,
        max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
        max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
    ) -> list[str]:
        dest = dest_root.resolve()
        dest.mkdir(parents=True, exist_ok=True)
        limits = {
            "max_members": max_members,
            "max_total_bytes": max_total_bytes,
            "max_member_bytes": max_member_bytes,
        }
        with open_source(tar_path) as probe_fh:
            magic = probe_fh.read(4)
        zstd_error: Any = tarfile.TarError
        try:
            if magic == ZSTD_MAGIC or tar_path.name.endswith(".zst"):
                zstd = _zstd_module()
                zstd_error = getattr(zstd, "ZstdError", tarfile.TarError)
                with open_source(tar_path) as raw_fh:
                    dctx = zstd.ZstdDecompressor()
                    with dctx.stream_reader(raw_fh) as zreader:
                        with tarfile.open(mode="r|*", fileobj=zreader) as tf:
                            return _extract_tar_object(tf, dest, overwrite=overwrite, **limits)
            with tarfile.open(tar_path, mode="r:*") as tf:
                return _extract_tar_object(tf, dest, overwrite=overwrite, **limits)
        except (
            tarfile.TarError,
            EOFError,
            lzma.LZMAError,
            gzip.BadGzipFile,
            zlib.error,
            zstd_error,
        ) as exc:
            # A target that is not a (complete) tar/compressed tar is a content problem,
            # never an internal error and never a filesystem error.
            raise GofileError(
                "INTEGRITY_ERROR", f"Archive is not a valid or complete tar file: {tar_path.name}"
            ) from exc


def _write_deterministic_tar_entries(
    tf: tarfile.TarFile, root: Path, plan: Mapping[str, Any]
) -> None:
    for drel in plan["directories"]:
        ti = tarfile.TarInfo(name=drel)
        ti.type = tarfile.DIRTYPE
        ti.mode = 0o755
        ti.mtime = 0
        ti.uid = ti.gid = 0
        ti.uname = ti.gname = ""
        tf.addfile(ti)
    for item in plan["files"]:
        rel = item["path"]
        with open_source(root / rel) as src_fh:
            st = os.fstat(src_fh.fileno())
            ti = tarfile.TarInfo(name=rel)
            ti.size = st.st_size
            ti.mtime = 0
            ti.mode = 0o755 if (st.st_mode & 0o111) else 0o644
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = ""
            tf.addfile(ti, fileobj=src_fh)


def build_tar_index(tar_path: Path) -> dict[str, Any]:
    """Scan an uncompressed `.tar` file and record exact `(offset, size, mode, sha256)` per file."""
    members: dict[str, dict[str, Any]] = {}
    with open_source(tar_path) as fh, tarfile.open(fileobj=fh, mode="r:") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            rel = _safe_tar_member_rel(member.name).as_posix()
            fh.seek(member.offset_data)
            rem = member.size
            h = hashlib.sha256()
            while rem > 0:
                chunk = fh.read(min(1 << 20, rem))
                if not chunk:
                    raise GofileError("INTEGRITY_ERROR", f"Truncated tar data for {rel}")
                h.update(chunk)
                rem -= len(chunk)
            members[rel] = {
                "offset": member.offset_data,
                "size": member.size,
                "mode": member.mode & 0o777,
                "sha256": h.hexdigest(),
            }
    return {"index_version": 1, "member_count": len(members), "members": members}


def _normalize_compression(compression: str) -> str:
    aliases = {"gzip": "gz", "zstd": "zst"}
    return aliases.get(compression, compression)


def build_deterministic_archive(
    source_dir: Path,
    archive_path: Path,
    *,
    compression: str = "gz",
    **selection: Any,
) -> dict[str, Any]:
    """Pack regular files selected by `plan_upload` into `.tar.gz`, `.tar.zst`, `.tar.xz`, or `.tar`."""
    compression = _normalize_compression(compression)
    if compression not in SUPPORTED_COMPRESSIONS:
        raise GofileError(
            "INVALID_INPUT",
            f"Unsupported archive compression {compression!r}; choose from {SUPPORTED_COMPRESSIONS}",
        )
    root = source_dir.resolve()
    if not root.is_dir() or root.is_symlink():
        raise GofileError("INVALID_INPUT", "Archive upload source must be a directory")
    plan = plan_upload(root, recursive=True, **selection)
    sha = hashlib.sha256()
    with open(archive_path, "wb") as raw_fh:
        if compression == "gz":
            with gzip.GzipFile(
                filename="", mode="wb", fileobj=raw_fh, mtime=0, compresslevel=6
            ) as gz:
                with tarfile.open(mode="w", fileobj=gz, format=tarfile.PAX_FORMAT) as tf:
                    _write_deterministic_tar_entries(tf, root, plan)
        elif compression == "zst":
            zstd = _zstd_module()
            cctx = zstd.ZstdCompressor(level=3)
            with cctx.stream_writer(raw_fh, closefd=False) as zw:
                with tarfile.open(mode="w|", fileobj=zw, format=tarfile.PAX_FORMAT) as tf:
                    _write_deterministic_tar_entries(tf, root, plan)
        elif compression == "xz":
            with lzma.open(raw_fh, mode="wb", preset=3) as xzw:
                with tarfile.open(mode="w", fileobj=xzw, format=tarfile.PAX_FORMAT) as tf:
                    _write_deterministic_tar_entries(tf, root, plan)
        else:
            with tarfile.open(mode="w", fileobj=raw_fh, format=tarfile.PAX_FORMAT) as tf:
                _write_deterministic_tar_entries(tf, root, plan)
        raw_fh.flush()
        os.fsync(raw_fh.fileno())
    with open_source(archive_path) as afh:
        archive_size = os.fstat(afh.fileno()).st_size
        for buf in iter(lambda: afh.read(1 << 20), b""):
            sha.update(buf)
    return {
        "compression": compression,
        "file_count": len(plan["files"]),
        "directory_count": len(plan["directories"]),
        "uncompressed_bytes": plan["total_bytes"],
        "archive_bytes": archive_size,
        "archive_sha256": sha.hexdigest(),
    }


def build_deterministic_targz(
    source_dir: Path, archive_path: Path, **selection: Any
) -> dict[str, Any]:
    """Pack regular files selected by `plan_upload` into a deterministic `.tar.gz`."""
    stats = build_deterministic_archive(source_dir, archive_path, compression="gz", **selection)
    return {k: v for k, v in stats.items() if k != "compression"}


def _file_digest_and_size(path: Path) -> tuple[str, int]:
    sha = hashlib.sha256()
    size = 0
    with open_source(path) as fh:
        for buf in iter(lambda: fh.read(1 << 20), b""):
            size += len(buf)
            sha.update(buf)
    return sha.hexdigest(), size


def _write_seekable_zstd_from_tar(
    tar_path: Path, archive_path: Path, *, frame_size: int = 1 << 20
) -> list[dict[str, Any]]:
    """Compress an uncompressed tar into independent zstd frames.

    Concatenated frames remain a regular ``.tar.zst`` stream, while the returned
    per-frame map lets clients fetch only the compressed byte ranges covering a
    requested member (true HTTP Range extraction, not a full-archive download).
    """
    if frame_size < 64 * 1024:
        raise GofileError("INVALID_INPUT", "Seekable zstd frame size must be at least 64 KiB")
    zstd = _zstd_module()
    compressor = zstd.ZstdCompressor(level=3)
    chunks: list[dict[str, Any]] = []
    compressed_offset = 0
    uncompressed_offset = 0
    with open_source(tar_path) as src, open(archive_path, "wb") as dst:
        while True:
            block = src.read(frame_size)
            if not block:
                break
            frame = compressor.compress(block)
            dst.write(frame)
            chunks.append(
                {
                    "offset": compressed_offset,
                    "compressed_size": len(frame),
                    "uncompressed_offset": uncompressed_offset,
                    "uncompressed_size": len(block),
                    "sha256": hashlib.sha256(block).hexdigest(),
                }
            )
            compressed_offset += len(frame)
            uncompressed_offset += len(block)
        dst.flush()
        os.fsync(dst.fileno())
    return chunks


def _archive_extension(compression: str) -> str:
    if compression == "gz":
        return ".tar.gz"
    if compression == "zst":
        return ".tar.zst"
    if compression == "xz":
        return ".tar.xz"
    return ".tar"


def archive_upload(
    client: Any,
    source_dir: Union[str, os.PathLike[str]],
    *,
    folder_id: Optional[str] = None,
    archive_name: Optional[str] = None,
    compression: str = "gz",
    with_index: bool = False,
    passphrase: Optional[str] = None,
    kdf: str = "pbkdf2",
    recipient_pubkey: Optional[str] = None,
    chunk_size: Optional[int] = None,
    workers: int = 4,
    public: bool = False,
    **selection: Any,
) -> dict[str, Any]:
    """Pack `source_dir` into `.tar.{gz,zst,xz}` or `.tar` (with optional `.gftidx` index) and upload."""
    compression = _normalize_compression(compression)
    if with_index and (
        compression not in ("none", "zst")
        or passphrase is not None
        or recipient_pubkey is not None
        or chunk_size is not None
    ):
        raise GofileError(
            "INVALID_INPUT",
            "Seekable `.gftidx` HTTP Range index requires `compression='none'` "
            "or `compression='zst'` without encryption/pack",
        )
    root = Path(source_dir).resolve()
    if not root.is_dir() or root.is_symlink():
        raise GofileError("INVALID_INPUT", "Archive upload source must be an existing directory")
    ext = _archive_extension(compression)
    stem = component(archive_name) if archive_name else component(root.name or "archive")
    if not any(stem.endswith(suf) for suf in (".tar.gz", ".tar.zst", ".tar.xz", ".tar")):
        stem = f"{stem}{ext}"

    with tempfile.TemporaryDirectory(prefix="gft-archive-up-") as tmp_str:
        tmp = Path(tmp_str)
        os.chmod(tmp, 0o700)
        tar_path = tmp / stem
        index_doc: Optional[dict[str, Any]] = None
        if with_index and compression == "zst":
            # Build one deterministic uncompressed tar, index its true member
            # offsets, then publish the exact same bytes as independent frames.
            plain_tar = tmp / f".{stem}.gftidx-source.tar"
            plain_stats = build_deterministic_archive(
                root, plain_tar, compression="none", **selection
            )
            index_doc = build_tar_index(plain_tar)
            chunks = _write_seekable_zstd_from_tar(plain_tar, tar_path)
            archive_sha, archive_size = _file_digest_and_size(tar_path)
            stats = {
                **plain_stats,
                "compression": "zst",
                "archive_bytes": archive_size,
                "archive_sha256": archive_sha,
            }
            index_doc.update(
                {
                    "compression": "zst",
                    "seekable": True,
                    "frame_size": 1 << 20,
                    "chunks": chunks,
                }
            )
            plain_tar.unlink(missing_ok=True)
        else:
            stats = build_deterministic_archive(
                root, tar_path, compression=compression, **selection
            )
            if with_index:
                index_doc = build_tar_index(tar_path)
                index_doc.update({"compression": "none", "seekable": True})

        upload_target = tar_path
        encrypted = False
        if passphrase is not None or recipient_pubkey is not None:
            enc_path = tmp / (stem + ENCRYPTED_SUFFIX)
            if kdf == "pbkdf2" and recipient_pubkey is None and passphrase is not None:
                encrypt_file(tar_path, enc_path, passphrase)
            else:
                encrypt_file(
                    tar_path, enc_path, passphrase, kdf=kdf, recipient_pubkey=recipient_pubkey
                )
            tar_path.unlink(missing_ok=True)
            upload_target = enc_path
            encrypted = True

        if chunk_size is not None:
            res = pack_upload(
                client,
                upload_target,
                folder_id=folder_id,
                chunk_size=chunk_size,
                workers=workers,
                public=public,
            )
            return {
                **res,
                "mode": "pack",
                "encrypted": encrypted,
                **stats,
            }

        res = client.upload(upload_target, folder_id=folder_id, public=public)
        out: dict[str, Any] = {
            **res,
            "mode": "single",
            "encrypted": encrypted,
            **stats,
        }
        if index_doc is not None:
            parent_id = folder_id or res.get("folder_id")
            idx_bytes = json.dumps(index_doc, indent=2).encode("utf-8")
            idx_name = f"{stem}{INDEX_SUFFIX}"
            end = time.monotonic() + float(getattr(client, "deadline", 600))
            idx_res = _upload_raw_buffer(
                client, idx_bytes, idx_name, str(parent_id), end, _can_stream_directly(client)
            )
            out["index_file_id"] = idx_res["file_id"]
            out["indexed_members"] = index_doc["member_count"]
        return out


def _iter_exact_frames(chunks: Any, sizes: list[int]) -> Any:
    """Re-frame a network byte stream into exact compressed frame payloads."""
    buffer = bytearray()
    targets = iter(sizes)
    target = next(targets, None)
    for chunk in chunks:
        if not chunk:
            continue
        buffer.extend(chunk)
        while target is not None and len(buffer) >= target:
            yield bytes(buffer[:target])
            del buffer[:target]
            target = next(targets, None)
    if target is not None:
        raise GofileError("INTEGRITY_ERROR", "Truncated HTTP Range member payload")


def archive_extract_member(
    client: Any,
    code: str,
    member_path: str,
    outdir: Union[str, os.PathLike[str]] = ".",
    *,
    password: Optional[str] = None,
) -> dict[str, Any]:
    """Extract one member from a remote `.gftidx`-indexed tar via HTTP Range."""
    # Uncompressed indexes need one byte range; seekable zstd indexes fetch
    # only the independent frames covering the requested member.

    norm_member = _safe_tar_member_rel(member_path).as_posix()
    dest_root = Path(outdir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    if not client.token:
        client.new_account()
    end = time.monotonic() + float(getattr(client, "deadline", 600))
    files = client.walk(code, password=password, _end=end)
    idx_items = [f for f in files if str(f.get("name", "")).endswith(INDEX_SUFFIX)]
    if len(idx_items) != 1:
        if idx_items:
            names = ", ".join(sorted(printable_name(f.get("name")) for f in idx_items)[:5])
            raise GofileError(
                "INVALID_INPUT",
                f"Remote folder contains {len(idx_items)} `.gftidx.json` indexes ({names}); "
                "pass the folder id that holds exactly one archive and its index",
            )
        raise GofileError(
            "NOT_FOUND",
            "Remote folder does not contain a `.gftidx.json` index; "
            "pass the folder id that holds the archive and its index",
        )

    idx_url = trusted_download_url(idx_items[0].get("link"))
    headers = {"Cookie": f"accountToken={client.token}", "Accept-Encoding": "identity"}

    def fetch_index(state: FetchState) -> Any:
        with client.session() as s:
            with s.get(
                idx_url, headers=headers, timeout=client.remaining(end), allow_redirects=True
            ) as r:
                state.retry_after = r.headers.get("Retry-After")
                if r.status_code != 200:
                    raise transient_status_error(r.status_code, "Archive index fetch")
                return json.loads(r.content.decode("utf-8"))

    idx_doc = fetch_with_retries(client, end, fetch_index, "Archive index fetch")

    tar_stem = str(idx_items[0]["name"])[: -len(INDEX_SUFFIX)]
    tar_items = [f for f in files if f.get("name") == tar_stem]
    if len(tar_items) != 1:
        raise GofileError("NOT_FOUND", f"Indexed tar archive not found: {tar_stem}")

    entry = (idx_doc.get("members") or {}).get(norm_member)
    if not isinstance(entry, dict):
        raise GofileError("NOT_FOUND", f"Member {norm_member!r} not found in archive index")

    offset = int(entry["offset"])
    size = int(entry["size"])
    expected_sha = str(entry["sha256"])

    parts = [component(p) for p in PurePosixPath(norm_member).parts]
    fmeta = {"name": parts[-1], "_parts": parts[:-1]}
    final_path = safe_destination(dest_root, fmeta)
    if final_path.exists():
        raise GofileError("COLLISION", f"Destination already exists: {final_path}")

    tar_url = trusted_download_url(tar_items[0].get("link"))
    compression = str(idx_doc.get("compression") or "none")
    frame_entries: list[dict[str, Any]] = []
    if compression == "zst":
        raw_frames = idx_doc.get("chunks")
        if not isinstance(raw_frames, list) or not raw_frames:
            raise GofileError("SCHEMA_ERROR", "Seekable zstd index has no frame map")
        uncompressed_end = offset + size
        for item in raw_frames:
            if not isinstance(item, dict):
                raise GofileError("SCHEMA_ERROR", "Malformed zstd frame map entry")
            frame_entries.append(item)
        selected: list[dict[str, Any]] = []
        for item in frame_entries:
            frame_start = int(item["uncompressed_offset"])
            frame_end = frame_start + int(item["uncompressed_size"])
            if frame_start < uncompressed_end and frame_end > offset:
                selected.append(item)
        if size > 0 and not selected:
            raise GofileError("INTEGRITY_ERROR", "Member has no covering zstd frames")
        frame_entries = selected
    elif compression != "none":
        raise GofileError("INVALID_INPUT", f"Unsupported `.gftidx` compression {compression!r}")

    with SafeStore(dest_root, fmeta) as store:
        try:
            with store.open(".part", "wb") as out_fh:
                written = 0
                if size > 0 and compression == "zst":
                    first = frame_entries[0]
                    last = frame_entries[-1]
                    range_start = int(first["offset"])
                    range_end = int(last["offset"]) + int(last["compressed_size"]) - 1
                    range_headers = {**headers, "Range": f"bytes={range_start}-{range_end}"}
                    zstd = _zstd_module()
                    dctx = zstd.ZstdDecompressor()
                    frame_sizes = [int(item["compressed_size"]) for item in frame_entries]

                    def fetch_frames(state: FetchState) -> tuple[int, str]:
                        # Each attempt restarts from the first covering frame so a replay
                        # never appends to a partially written member.
                        out_fh.seek(0)
                        out_fh.truncate()
                        digest = hashlib.sha256()
                        count = 0
                        with client.session() as s:
                            with s.get(
                                tar_url,
                                headers=range_headers,
                                stream=True,
                                timeout=client.remaining(end),
                                allow_redirects=True,
                            ) as r:
                                state.retry_after = r.headers.get("Retry-After")
                                if r.status_code != 206:
                                    raise transient_status_error(
                                        r.status_code, "Archive member range fetch"
                                    )
                                framed = _iter_exact_frames(r.iter_content(1 << 20), frame_sizes)
                                for meta, frame in zip(frame_entries, framed):
                                    client.remaining(end)
                                    client.limiter.consume(
                                        len(frame), end, getattr(client, "cancel_event", None)
                                    )
                                    try:
                                        plain = dctx.decompress(frame)
                                    except Exception:
                                        raise GofileError(
                                            "INTEGRITY_ERROR", "Invalid compressed zstd frame"
                                        ) from None
                                    frame_plain_offset = int(meta["uncompressed_offset"])
                                    if len(plain) != int(meta["uncompressed_size"]) or (
                                        hashlib.sha256(plain).hexdigest() != str(meta["sha256"])
                                    ):
                                        raise GofileError(
                                            "INTEGRITY_ERROR",
                                            "Compressed frame failed verification",
                                        )
                                    take_start = max(offset, frame_plain_offset)
                                    take_end = min(
                                        offset + size,
                                        frame_plain_offset + len(plain),
                                    )
                                    if take_start < take_end:
                                        piece = plain[
                                            take_start - frame_plain_offset : take_end
                                            - frame_plain_offset
                                        ]
                                        digest.update(piece)
                                        out_fh.write(piece)
                                        count += len(piece)
                        if count != size:
                            raise GofileError(
                                "INTEGRITY_ERROR", "Truncated HTTP Range member payload"
                            )
                        return count, digest.hexdigest()

                    written, member_sha = fetch_with_retries(
                        client, end, fetch_frames, "Archive member range fetch"
                    )
                elif size > 0:
                    range_headers = {
                        **headers,
                        "Range": f"bytes={offset}-{offset + size - 1}",
                    }

                    def fetch_member(state: FetchState) -> tuple[int, str]:
                        out_fh.seek(0)
                        out_fh.truncate()
                        digest = hashlib.sha256()
                        count = 0
                        with client.session() as s:
                            with s.get(
                                tar_url,
                                headers=range_headers,
                                stream=True,
                                timeout=client.remaining(end),
                                allow_redirects=True,
                            ) as r:
                                state.retry_after = r.headers.get("Retry-After")
                                if r.status_code != 206:
                                    raise transient_status_error(
                                        r.status_code, "Archive member range fetch"
                                    )
                                for chunk in r.iter_content(1 << 20):
                                    client.remaining(end)
                                    if chunk:
                                        client.limiter.consume(
                                            len(chunk), end, getattr(client, "cancel_event", None)
                                        )
                                        digest.update(chunk)
                                        out_fh.write(chunk)
                                        count += len(chunk)
                        if count != size:
                            raise GofileError(
                                "INTEGRITY_ERROR", "Truncated HTTP Range member payload"
                            )
                        return count, digest.hexdigest()

                    written, member_sha = fetch_with_retries(
                        client, end, fetch_member, "Archive member range fetch"
                    )
                else:
                    member_sha = hashlib.sha256(b"").hexdigest()
                out_fh.flush()
                os.fsync(out_fh.fileno())
            if member_sha != expected_sha:
                store.remove(".part")
                raise GofileError("INTEGRITY_ERROR", "Extracted member failed SHA-256 verification")
            store.commit()
        except BaseException:
            store.remove(".part")
            raise
    os.chmod(final_path, int(entry.get("mode") or 0o644) & 0o777)
    return {
        "ok": True,
        "member": norm_member,
        "path": str(final_path),
        "size": size,
        "sha256": member_sha,
        "verified": True,
    }


def archive_download(
    client: Any,
    code: str,
    outdir: Union[str, os.PathLike[str]] = ".",
    *,
    passphrase: Optional[str] = None,
    private_key: Optional[str] = None,
    password: Optional[str] = None,
    workers: int = 4,
    segments: int = 1,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Download a remote `.tar.{gz,zst,xz}` / `.gftenc` (or `.gftpack`), decrypt, and safely extract."""
    dest_root = Path(outdir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="gft-archive-dl-", dir=str(dest_root)) as staging_str:
        staging = Path(staging_str)
        os.chmod(staging, 0o700)
        dl = client.download(
            code, staging, workers=workers, segments=segments, verify=True, password=password
        )
        failed = [r for r in dl if not r.get("ok")]
        if failed:
            raise GofileError("PARTIAL_FAILURE", f"{len(failed)} archive files failed to download")

        manifests = list(staging.rglob(f"*{MANIFEST_SUFFIX}"))
        if manifests:
            unpack_dir = staging / "_reassembled"
            unpack_dir.mkdir()
            manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
            orig_name = component(manifest["original_name"])
            bundle_path = unpack_dir / orig_name
            with open(bundle_path, "wb") as out_fh:
                for part in manifest["parts"]:
                    pname = component(part["name"])
                    matches = list(staging.rglob(pname))
                    if len(matches) != 1:
                        raise GofileError("INTEGRITY_ERROR", f"Missing archive pack part: {pname}")
                    with open_source(matches[0]) as pfh:
                        for buf in iter(lambda: pfh.read(1 << 20), b""):
                            out_fh.write(buf)
        else:
            files = [
                p for p in staging.rglob("*") if p.is_file() and not p.name.endswith(INDEX_SUFFIX)
            ]
            if len(files) != 1:
                raise GofileError(
                    "SCHEMA_ERROR",
                    f"Expected a single remote archive file, found {len(files)} files",
                )
            bundle_path = files[0]

        decrypted = False
        if bundle_path.name.endswith(ENCRYPTED_SUFFIX):
            if not passphrase and not private_key:
                raise GofileError(
                    "AUTH_REQUIRED",
                    "Archive is GFTENC-encrypted; supply --key-env or --identity-key-env to decrypt before extraction",
                )
            plain_tar = staging / bundle_path.name[: -len(ENCRYPTED_SUFFIX)]
            if private_key is None and passphrase is not None:
                decrypt_file(bundle_path, plain_tar, passphrase)
            else:
                decrypt_file(bundle_path, plain_tar, passphrase, private_key=private_key)
            bundle_path = plain_tar
            decrypted = True

        extracted = SafeTarExtractor.extract_all(bundle_path, dest_root, overwrite=overwrite)

    return {
        "ok": True,
        "outdir": str(dest_root),
        "extracted_count": len(extracted),
        "files": extracted,
        "decrypted": decrypted,
    }


__all__ = [
    "INDEX_SUFFIX",
    "SUPPORTED_COMPRESSIONS",
    "SafeTarExtractor",
    "archive_download",
    "archive_extract_member",
    "archive_upload",
    "build_deterministic_archive",
    "build_deterministic_targz",
    "build_tar_index",
]
