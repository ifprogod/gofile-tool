"""Pure file selection and network-free transfer plans."""

from collections.abc import Iterable, Mapping
from fnmatch import fnmatchcase
from os import PathLike
from pathlib import PurePosixPath
from typing import Optional, TypeVar, Union, cast

from gofile_tool.errors import GofileError

_Metadata = TypeVar("_Metadata", bound=Mapping[str, object])
_PathPart = Union[str, PathLike[str]]


def _valid_integer_limit(value: object, minimum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def select_files(
    files: Iterable[_Metadata],
    *,
    include: Optional[str] = None,
    exclude: Optional[str] = None,
    min_size: int = 0,
    max_size: Optional[int] = None,
    max_files: int = 10_000_000,
) -> list[_Metadata]:
    """Select metadata by portable relative path, without downloading content."""
    if (
        not _valid_integer_limit(min_size, 0)
        or (max_size is not None and (not _valid_integer_limit(max_size, 0) or max_size < min_size))
        or not _valid_integer_limit(max_files, 1)
    ):
        raise GofileError("INVALID_INPUT", "Invalid size or file-count limits")
    selected = []
    for item in files:
        # Metadata originates at a dynamic service/filesystem boundary; the
        # casts preserve existing runtime behavior and do not validate inputs.
        path = str(
            PurePosixPath(
                *cast(Iterable[_PathPart], item.get("_parts", [])), cast(_PathPart, item["name"])
            )
        )
        size = item.get("size", 0)
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise GofileError("SCHEMA_ERROR", "File metadata contains an invalid size")
        if include and not fnmatchcase(path, include):
            continue
        if exclude and fnmatchcase(path, exclude):
            continue
        if size < min_size or (max_size is not None and size > max_size):
            continue
        selected.append(item)
        if len(selected) > max_files:
            raise GofileError("INVALID_INPUT", "Selection exceeds --max-files")
    return selected
