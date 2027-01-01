#!/usr/bin/env python3
"""Check release archive size, paths, hygiene and required package resources.

Archives are inspected without extraction or executing their contents. This is
packaging validation, not a malware scanner or publisher authentication.
"""

import argparse
import json
import stat
import tarfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Optional

_FORBIDDEN_DIRS = {
    ".git",
    ".venv",
    ".cache",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    "reports",
    "node_modules",
    "_audit",
}
_FORBIDDEN_FILES = {
    ".env",
    ".netrc",
    ".git-credentials",
    "AUDIT_REPORT.md",
    "DELTA_REPORT.md",
    "EXECUTION_LOG.md",
}
_REQUIRED = ("schema.json", "py.typed", "LICENSE", "NOTICE", "MIT-original.txt")


def check_archive(path: Path, *, max_bytes: int = 20 * 1024 * 1024) -> dict[str, object]:
    """Reject unsafe or polluted archives and missing runtime/license resources."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Artifact must be a regular non-symlink file")
    if max_bytes <= 0 or path.stat().st_size > max_bytes:
        raise ValueError("Artifact exceeds size limit")
    entries: list[tuple[str, int, bool]]
    if path.name.endswith(".whl"):
        with zipfile.ZipFile(path) as archive:
            entries = [
                (item.filename, item.file_size, stat.S_ISLNK(item.external_attr >> 16))
                for item in archive.infolist()
            ]
    elif path.name.endswith(".tar.gz"):
        with tarfile.open(path, "r:gz") as archive:
            entries = [
                (item.name, item.size, not (item.isfile() or item.isdir())) for item in archive
            ]
    else:
        raise ValueError("Expected a wheel or .tar.gz source distribution")
    if not entries or len(entries) > 2000:
        raise ValueError("Invalid archive member count")
    if sum(size for _, size, _ in entries) > max_bytes:
        raise ValueError("Expanded artifact exceeds size limit")
    names: set[str] = set()
    for name, _, special in entries:
        parts = PurePosixPath(name).parts
        if (
            special
            or not parts
            or name.startswith("/")
            or "\\" in name
            or ".." in parts
            or ":" in parts[0]
            or name in names
        ):
            raise ValueError("Unsafe or duplicate archive member")
        names.add(name)
        leaf = parts[-1]
        if (
            set(parts) & _FORBIDDEN_DIRS
            or leaf in _FORBIDDEN_FILES
            or leaf.startswith(".env.")
            or leaf.endswith((".pyc", ".pyo", ".token", ".part"))
        ):
            raise ValueError("Unwanted file in release archive: " + name)
    for required in _REQUIRED:
        if not any(PurePosixPath(name).name == required for name in names):
            raise ValueError("Missing required package resource: " + required)
    if path.name.endswith(".whl"):
        if not {"gofile_tool/schema.json", "gofile_tool/py.typed"} <= names:
            raise ValueError("Missing wheel runtime resources")
        if not any(name.endswith(".dist-info/METADATA") for name in names):
            raise ValueError("Missing wheel metadata")
    elif not any(name.endswith("/pyproject.toml") for name in names):
        raise ValueError("Missing source project metadata")
    return {
        "artifact": path.name,
        "bytes": path.stat().st_size,
        "members": len(entries),
        "ok": True,
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--artifacts", type=Path, default=Path("dist"))
    parser.add_argument("--max-mib", type=int, default=20)
    args = parser.parse_args(argv)
    try:
        files = sorted(args.artifacts.iterdir())
        if not any(p.name.endswith(".whl") for p in files) or not any(
            p.name.endswith(".tar.gz") for p in files
        ):
            raise ValueError("Both wheel and source distribution are required")
        reports = [check_archive(p, max_bytes=args.max_mib * 1024 * 1024) for p in files]
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        return 1
    print(json.dumps({"ok": True, "artifacts": reports}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
