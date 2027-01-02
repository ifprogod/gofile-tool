"""Cross-platform developer tasks using the active Python environment.

No dependency installation, live provider tests, cleanup, or publishing is implicit. Run from any
directory: `python /path/to/checkout/tools/dev.py check`.
"""

import argparse
import importlib.util
import os
import shlex
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
PATHS = ("src", "tests", "tools", "examples", "typings", "skills")
# Commands are token lists, not shell strings. Keep source paths checkout-relative.
TASKS: dict[str, tuple[tuple[str, ...], ...]] = {
    "lint": (("-m", "ruff", "check", *PATHS),),
    "format-check": (("-m", "ruff", "format", "--check", *PATHS),),
    "format": (("-m", "ruff", "format", *PATHS),),
    "types": (
        ("-m", "mypy", "--strict", "src/gofile_tool"),
        ("-m", "mypy", "--strict", "--explicit-package-bases", "tools", "examples"),
        ("-m", "mypy", "--strict", "tests/fixtures/service.py"),
    ),
    "security": (("-m", "bandit", "-r", "src/gofile_tool", "-q"),),
    "complexity": (("tools/quality/complexity_gate.py",),),
    "docs": (
        ("tools/quality/build_pypi_description.py", "--check"),
        ("tools/quality/generate_cli_reference.py", "--check"),
        ("tools/quality/scan_vi_cli_reference.py",),
        ("tools/quality/scan_doc_pairs.py",),
        ("tools/quality/check_docs.py",),
        ("tools/quality/check_doc_parity.py",),
        ("tools/quality/check_i18n_coverage.py",),
        ("tools/quality/check_site_stats.py",),
        ("tools/quality/audit_project_structure.py",),
    ),
    "docs-generate": (
        ("tools/quality/build_pypi_description.py",),
        ("tools/quality/generate_cli_reference.py",),
    ),
    "test": (
        (
            "-m",
            "pytest",
            "-q",
            "--cov=gofile_tool",
            "--cov-branch",
            "--cov-fail-under=100",
            "--cov-report=term",
        ),
    ),
    "test-fast": (("-m", "pytest", "-q"),),
}
CHECK_TASKS = ("lint", "format-check", "types", "security", "complexity", "docs", "test")

#: Module import names that the bundled gates need on top of the plain ``-m <module>`` runners.
EXTRA_MODULES = {"pytest": ("pytest_cov",)}

#: Script gates run through the same interpreter, so their imports are checked the same way.
SCRIPT_MODULES: dict[str, tuple[str, ...]] = {"tools/quality/complexity_gate.py": ("radon",)}

#: Tasks that import the package itself, which an interpreter only has after an editable install.
PACKAGE_MODULES: dict[str, tuple[str, ...]] = {
    "test": ("gofile_tool",),
    "test-fast": ("gofile_tool",),
}


def commands(task: str) -> tuple[tuple[str, ...], ...]:
    if task == "check":
        return tuple(command for name in CHECK_TASKS for command in TASKS[name])
    if task == "build":
        # Build is separate from check and never uploads anything.
        return (("-m", "build", "--no-isolation"),)
    return TASKS[task]


def required_modules(task: str) -> tuple[str, ...]:
    """Return the importable modules `task` runs, in first-use order.

    Every gate is started as ``python -m <module>`` (the script gates map to their imports in
    `SCRIPT_MODULES`), so the module name is the requirement; pytest additionally needs its
    coverage plugin. Asking first turns a missing tool into one
    readable line instead of a traceback several minutes into the chain.
    """
    found: list[str] = []
    for command in commands(task):
        if command[0] in SCRIPT_MODULES:
            modules = list(SCRIPT_MODULES[command[0]])
        elif len(command) >= 2 and command[0] == "-m":
            modules = [command[1], *EXTRA_MODULES.get(command[1], ())]
        else:
            continue
        found.extend(module for module in modules if module not in found)
    found.extend(module for module in PACKAGE_MODULES.get(task, ()) if module not in found)
    return tuple(found)


def missing_modules(task: str) -> tuple[str, ...]:
    """Return the modules of `task` that this interpreter cannot import."""
    return tuple(
        module for module in required_modules(task) if importlib.util.find_spec(module) is None
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("task", choices=(*TASKS, "check", "build"))
    parser.add_argument(
        "--dry-run", action="store_true", help="print commands without running them"
    )
    args = parser.parse_args(argv)
    missing = missing_modules(args.task)
    if missing and not args.dry_run:
        print(
            f"task {args.task!r} needs modules this interpreter ({sys.executable}) lacks: "
            + ", ".join(missing)
            + "\ninstall them here:      "
            + f"{sys.executable} -m pip install -e . -r requirements-dev.txt"
            + "\nor use the project env:  "
            + f".venv/bin/python tools/dev.py {args.task}",
            file=sys.stderr,
        )
        return 2
    env = os.environ.copy()
    env["MYPYPATH"] = os.pathsep.join(str(ROOT / path) for path in ("src", "typings"))
    for command in commands(args.task):
        argv_command = [sys.executable, *command]
        print("+ " + shlex.join(argv_command), flush=True)
        if args.dry_run:
            continue
        try:
            result = subprocess.run(argv_command, cwd=ROOT, env=env, check=False, shell=False)
        except KeyboardInterrupt:
            return 130
        except OSError:
            print(
                "Unable to start task. Check the active environment and developer dependencies.",
                file=sys.stderr,
            )
            return 6
        if result.returncode:
            print("Task failed; remaining commands were not run.", file=sys.stderr)
            return result.returncode if result.returncode > 0 else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
