"""Inspect, validate, and install the bundled `gofile-tool` Agent Skill (`gft skill`)."""

import argparse
import ast
import hashlib
import os
import shutil
from collections.abc import Sequence
from importlib.resources import files
from pathlib import Path
from typing import Any

from gofile_tool import __version__
from gofile_tool.cli.output import emit, empty_envelope, output_mode
from gofile_tool.cli.presentation import add_display_arguments, display_options
from gofile_tool.cli.vocabulary import FrontendParser
from gofile_tool.errors import GofileError

_SKILL_FILES = (
    "SKILL.md",
    "references/limits-and-contracts.md",
    "scripts/preflight_check.py",
    "scripts/reconcile_inflight.py",
    "scripts/cleanup_locks.py",
)


def _skill_root() -> Path:
    return Path(str(files("gofile_tool.skill"))).resolve()


def list_skill_files() -> dict[str, Any]:
    """List the bundled skill files with their size and SHA-256, without reading a token."""
    root = _skill_root()
    entries: list[dict[str, Any]] = []
    for rel in _SKILL_FILES:
        path = root / rel
        if not path.is_file():
            entries.append({"file": rel, "bytes": None, "sha256": None, "present": False})
            continue
        payload = path.read_bytes()
        entries.append(
            {
                "file": rel,
                "bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "present": True,
            }
        )
    return {
        "skill_name": "gofile-tool",
        "version": __version__,
        "root": str(root),
        "files": entries,
        "missing": [entry["file"] for entry in entries if not entry["present"]],
    }


def validate_bundled_skill() -> dict[str, Any]:
    """Validate bundled `SKILL.md` frontmatter, reference files, and helper script AST offline."""
    root = _skill_root()
    missing = [rel for rel in _SKILL_FILES if not (root / rel).is_file()]
    if missing:
        raise GofileError("INTERNAL_ERROR", f"Bundled skill missing files: {', '.join(missing)}")
    skill_md = (root / "SKILL.md").read_text(encoding="utf-8")
    if not skill_md.startswith("---\n") or f"package_version: {__version__}" not in skill_md:
        raise GofileError("INTERNAL_ERROR", "Bundled SKILL.md frontmatter or version mismatch")
    checked_scripts: list[str] = []
    for rel in _SKILL_FILES:
        if rel.endswith(".py"):
            src = (root / rel).read_text(encoding="utf-8")
            ast.parse(src, filename=rel)
            checked_scripts.append(rel)
    return {
        "valid": True,
        "skill_name": "gofile-tool",
        "version": __version__,
        "root": str(root),
        "files": list(_SKILL_FILES),
        "verified_scripts": checked_scripts,
    }


def install_skill(dest_parent: Path, *, force: bool = False) -> dict[str, Any]:
    """Copy the bundled `gofile-tool` skill directory into `dest_parent / 'gofile-tool'`."""
    parent = Path(dest_parent).expanduser().resolve()
    if parent.exists() and (parent.is_symlink() or not parent.is_dir()):
        raise GofileError("UNSAFE_PATH", "Skill install parent must be a non-symlink directory")
    parent.mkdir(parents=True, exist_ok=True)
    target = parent / "gofile-tool"
    if os.path.lexists(target):
        if target.is_symlink():
            raise GofileError("UNSAFE_PATH", "Refusing to overwrite symlink skill target")
        if not force:
            raise GofileError(
                "COLLISION",
                f"Skill directory already exists: {target} (pass --force to overwrite)",
            )
        shutil.rmtree(target)

    src_root = _skill_root()
    installed: list[str] = []
    for rel in _SKILL_FILES:
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src_root / rel, dst)
        os.chmod(dst, 0o755 if rel.endswith(".py") else 0o644)
        installed.append(rel)
    return {
        "installed": True,
        "skill_name": "gofile-tool",
        "version": __version__,
        "destination": str(target),
        "files": installed,
    }


def skill_parser() -> argparse.ArgumentParser:
    """Build the `gft skill` parser for the bundled Agent Skill."""
    parser = FrontendParser(
        prog="gft skill",
        description="Inspect, validate, or install the official bundled gofile-tool Agent Skill.",
        epilog=("Example: gft skill check\nExample: gft skill install -o ~/.claude/skills"),
    )
    parser.add_argument(
        "action",
        choices=("show", "path", "list", "check", "install"),
        help="skill operation to run",
    )
    parser.add_argument(
        "-o",
        "--out",
        default="./.agents/skills",
        help="parent skills directory for `install` (default: ./.agents/skills)",
    )
    parser.add_argument(
        "--force", action="store_true", help="overwrite an existing gofile-tool skill directory"
    )
    parser.add_argument(
        "--format",
        choices=("auto", "json", "plain", "rich"),
        default="auto",
        help="terminal presentation; auto picks rich on a TTY and JSON otherwise",
    )
    parser.add_argument("--json", action="store_true", help="print the stable JSON envelope")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI color")
    add_display_arguments(parser)
    return parser


def skill_main(argv: Sequence[str]) -> int:
    """Run one skill action, print its envelope, and return the exit code."""
    args = skill_parser().parse_args(argv)
    envelope = empty_envelope()
    envelope["command"] = "skill"
    try:
        root = _skill_root()
        if args.action == "path":
            data: Any = {
                "skill_name": "gofile-tool",
                "version": __version__,
                "path": str(root),
                "skill_md": str(root / "SKILL.md"),
            }
        elif args.action == "show":
            data = {
                "skill_name": "gofile-tool",
                "version": __version__,
                "content": (root / "SKILL.md").read_text(encoding="utf-8"),
            }
        elif args.action == "list":
            data = list_skill_files()
        elif args.action == "check":
            data = validate_bundled_skill()
        else:
            validate_bundled_skill()
            data = install_skill(Path(args.out), force=args.force)
        envelope.update(ok=True, data=data)
        code = 0
    except (GofileError, OSError) as exc:
        err = (
            exc
            if isinstance(exc, GofileError)
            else GofileError("FILESYSTEM_ERROR", str(exc.strerror or exc))
        )
        envelope["error"] = err.as_dict()
        code = err.exit_code
    emit(envelope, output_mode(args), args.no_color, **display_options(args))
    return code
