"""Pack manifest schema validation and loading."""

import json
from typing import Any, cast

from gofile_tool.errors import GofileError
from gofile_tool.transfers.erasure import MAX_DATA_SHARDS, MAX_PARITY_SHARDS


def _manifest_error(detail: str) -> GofileError:
    return GofileError("SCHEMA_ERROR", f"Unsupported or malformed gftpack manifest: {detail}")


def _optional_str(value: Any) -> bool:
    return value is None or isinstance(value, str)


def _is_count(value: Any) -> bool:
    return type(value) is int and value >= 0


def _validate_header(manifest: Any) -> list[Any]:
    """Validate the manifest envelope and return the `parts` list."""
    if (
        not isinstance(manifest, dict)
        or manifest.get("pack_version") not in (1, 2)
        or type(manifest["pack_version"]) is not int
        or not isinstance(manifest.get("parts"), list)
        or not isinstance(manifest.get("original_name"), str)
        or not manifest["original_name"]
        or not _is_count(manifest.get("total_size"))
    ):
        raise GofileError("SCHEMA_ERROR", "Unsupported or malformed gftpack manifest")
    parts: list[Any] = manifest["parts"]
    part_count = manifest.get("part_count")
    if part_count is not None and (type(part_count) is not int or part_count != len(parts)):
        raise _manifest_error("part_count does not match the parts list")
    return parts


def _validate_parts(manifest: dict[str, Any], parts: list[Any]) -> tuple[set[str], int]:
    """Validate part entries; return the used names and the covered byte count."""
    names: set[str] = set()
    cursor = 0
    for position, part in enumerate(parts):
        if not isinstance(part, dict):
            raise _manifest_error(f"part #{position} is not an object")
        name = part.get("name")
        codec = part.get("codec")
        if (
            not isinstance(name, str)
            or not name
            or not _is_count(part.get("size"))
            or not _is_count(part.get("offset"))
            or not isinstance(part.get("sha256"), str)
            or not part["sha256"]
            or not _optional_str(part.get("shard_code"))
            or (codec is not None and codec not in ("deflate", "zstd"))
            or (part.get("wire_size") is not None and not _is_count(part.get("wire_size")))
            or name in names
        ):
            raise _manifest_error(f"part #{position} has missing, malformed or duplicate fields")
        if part["offset"] != cursor:
            raise _manifest_error(f"part #{position} does not start at offset {cursor}")
        cursor += part["size"]
        names.add(name)
    if cursor != manifest["total_size"]:
        raise _manifest_error("parts do not cover total_size")
    return names, cursor


def _validate_digest_and_chunk_fields(manifest: dict[str, Any]) -> None:
    """Validate optional whole-file digest fields and the chunk size."""
    for field in ("sha256", "merkle_sha256"):
        if not _optional_str(manifest.get(field)):
            raise _manifest_error(f"{field} must be a string")
    if manifest.get("chunk_size") is not None and not _is_count(manifest["chunk_size"]):
        raise _manifest_error("chunk_size must be a non-negative integer")


def _validate_parity_entry(
    entry: Any,
    position: int,
    parity_count: int,
    shard_unit: int,
    names: set[str],
    indices: set[int],
) -> tuple[int, str]:
    """Validate one parity entry; return its `(index, name)` on success."""
    if not isinstance(entry, dict):
        raise _manifest_error(f"parity #{position} is not an object")
    index = entry.get("index")
    pname = entry.get("name")
    if (
        type(index) is not int
        or not 0 <= index < parity_count
        or index in indices
        or not isinstance(pname, str)
        or not pname
        or pname in names
        or type(entry.get("size")) is not int
        or entry["size"] != shard_unit
        or not isinstance(entry.get("sha256"), str)
        or not entry["sha256"]
        or not _optional_str(entry.get("shard_code"))
    ):
        raise _manifest_error(f"parity #{position} has missing, malformed or duplicate fields")
    return index, pname


def _validate_parity(manifest: dict[str, Any], parts: list[Any], names: set[str]) -> None:
    """Validate the optional Reed-Solomon parity declaration and its entries."""
    parity_count = manifest.get("parity_shards")
    if parity_count is not None and not _is_count(parity_count):
        raise _manifest_error("parity_shards must be a non-negative integer")
    parity_list = manifest.get("parity")
    if parity_list is not None and not isinstance(parity_list, list):
        raise _manifest_error("parity must be a list")
    if parity_count and not parity_list:
        raise _manifest_error("parity_shards declared without parity entries")
    if parity_list:
        shard_unit = manifest.get("shard_unit")
        if type(shard_unit) is not int or shard_unit <= 0:
            raise _manifest_error("parity entries require a positive shard_unit")
        if parity_count != len(parity_list):
            raise _manifest_error("parity_shards does not match the parity entries")
        if len(parts) > MAX_DATA_SHARDS or parity_count > MAX_PARITY_SHARDS:
            raise _manifest_error("shard counts exceed the Reed-Solomon limits")
        if any(part["size"] > shard_unit for part in parts):
            raise _manifest_error("a part is larger than shard_unit")
        indices: set[int] = set()
        for position, entry in enumerate(parity_list):
            index, pname = _validate_parity_entry(
                entry, position, parity_count, shard_unit, names, indices
            )
            indices.add(index)
            names.add(pname)


def _validate_manifest_schema(manifest: Any) -> dict[str, Any]:
    """Validate a `.gftpack.json` document; every structural defect is a `SCHEMA_ERROR`.

    A manifest drives offsets, sizes, and shard selection, so anything that would later raise
    `KeyError`/`TypeError` (or write outside the intended layout) is rejected here.
    """
    parts = _validate_header(manifest)
    names, _cursor = _validate_parts(manifest, parts)
    _validate_digest_and_chunk_fields(manifest)
    _validate_parity(manifest, parts, names)
    return cast(dict[str, Any], manifest)


def _load_manifest(raw: bytes) -> dict[str, Any]:
    """Decode and validate a `.gftpack.json` payload; malformed input is a `SCHEMA_ERROR`."""
    try:
        document = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise _manifest_error(f"not valid UTF-8 JSON ({exc})") from None
    return _validate_manifest_schema(document)
