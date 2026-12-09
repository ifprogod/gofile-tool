"""Snapshot document encoding, decoding, and listing."""

import io
import json
import time
from typing import Any, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.transfers.crypto import MAGIC, MAGIC_V2, decrypt_stream, encrypt_stream
from gofile_tool.transfers.signing import SIGNATURE_FIELD

from .common import SNAPSHOT_SUFFIX, _open_or_verify_repo
from .objects import _list_folder_all, _read_remote_bytes


def _encode_snapshot_doc(doc: dict[str, Any], passphrase: Optional[str]) -> bytes:
    """Serialize a snapshot document, encrypting it when the repository is encrypted.

    Snapshot metadata (paths, sizes, per-file SHA-256, tags) is as sensitive as the
    chunks: in an encrypted repository it is stored as a `GFTENC` stream so that
    folder access alone does not reveal it.
    """
    raw = json.dumps(doc, indent=2).encode("utf-8")
    if not passphrase:
        return raw
    sink = io.BytesIO()
    encrypt_stream(io.BytesIO(raw), sink, passphrase=passphrase)
    return sink.getvalue()


def _decode_snapshot_doc(raw: bytes, passphrase: Optional[str]) -> dict[str, Any]:
    """Decode a snapshot document, decrypting `GFTENC01`/`GFTENC02` metadata when present.

    Plaintext documents written by earlier versions stay readable.
    """
    if raw.startswith(MAGIC) or raw.startswith(MAGIC_V2):
        if not passphrase:
            raise GofileError(
                "AUTH_REQUIRED", "Encrypted snapshot metadata requires passphrase (`--key-env`)"
            )
        sink = io.BytesIO()
        decrypt_stream(io.BytesIO(raw), sink, passphrase=passphrase)
        raw = sink.getvalue()
    doc = json.loads(raw.decode("utf-8"))
    if not isinstance(doc, dict):
        raise GofileError("SCHEMA_ERROR", "Snapshot document is not an object")
    return doc


def _require_passphrase_for_encrypted(cfg: dict[str, Any], passphrase: Optional[str]) -> None:
    """Fail closed: an encrypted repository never exposes metadata without its key."""
    if bool(cfg.get("encrypted")) and not passphrase:
        raise GofileError("AUTH_REQUIRED", "Encrypted repository requires passphrase (`--key-env`)")


def repo_snapshots(
    client: Any, folder_id: str, *, passphrase: Optional[str] = None
) -> dict[str, Any]:
    """List all point-in-time snapshots stored in `folder_id`.

    An encrypted repository requires its passphrase: snapshot metadata is never
    listed without the key.
    """
    client.require_owner()
    end = time.monotonic() + float(getattr(client, "deadline", 600))
    cfg, _, snap_folder_id, _ = _open_or_verify_repo(client, normalize_code(folder_id), end)
    _require_passphrase_for_encrypted(cfg, passphrase)
    _, snap_files = _list_folder_all(client, snap_folder_id, end)
    items: list[dict[str, Any]] = []
    for nm, meta in sorted(snap_files.items()):
        if not nm.endswith(SNAPSHOT_SUFFIX):
            continue
        doc = _decode_snapshot_doc(_read_remote_bytes(client, meta, end), passphrase)
        items.append(
            {
                "snapshot_id": doc.get("snapshot_id"),
                "created_at": doc.get("created_at"),
                "tag": doc.get("tag") or "",
                "file_count": doc.get("file_count", 0),
                "total_bytes": doc.get("total_bytes", 0),
                "signed": SIGNATURE_FIELD in doc,
            }
        )
    items.sort(key=lambda s: (int(s.get("created_at") or 0), str(s.get("snapshot_id") or "")))
    return {
        "ok": True,
        "folder_id": normalize_code(folder_id),
        "encrypted": bool(cfg.get("encrypted")),
        "count": len(items),
        "snapshots": items,
    }
