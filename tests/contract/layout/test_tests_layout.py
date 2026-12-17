"""Layout contract for `tests/`: exact membership, package chain, naming, and mirrors.

The golden lists live in `golden.py`. Adding, moving, or renaming a test is a layout change: update
that file in the same commit.
"""

import ast
import re
from pathlib import Path

from tests.contract.layout.golden import GROUP_ONLY, HELPERS, MEMBERSHIP, ROOT

TESTS = ROOT / "tests"
RUNTIME = ROOT / "src" / "gofile_tool"

BANNED_REFERENCES = re.compile(
    r"tests[/.]unit[/.]test_v0\d\d_|tests[/.]unit[/.]test_wave|tests[/.]platform|"
    r"OPERATIONS_AND_QUEUE|test_windows_adapters_fake"
)
OPAQUE_NAMES = re.compile(
    r"^test_(?:v\d{3}_.+|wave\d.*|gap_fill\d*|misc|stuff|temp\d*|d_batch|batch\d*)$"
)
SCAN_FILES = (
    ".dockerignore",
    ".editorconfig",
    ".gitattributes",
    ".gitignore",
    "CONTRIBUTING.md",
    "Dockerfile",
    "MANIFEST.in",
    "README.en.md",
    "README.md",
    "SECURITY.md",
    "pyproject.toml",
    "setup.cfg",
)
SCAN_DIRS = (
    ".github",
    "LICENSES",
    "constraints",
    "docker",
    "docs",
    "examples",
    "skills",
    "src",
    "tests",
    "tools",
    "typings",
)
LAYOUT_DOCS = (
    ROOT / "docs/development/layout-map.md",
    ROOT / "docs/development/layout-map.vi.md",
    ROOT / "docs/development/workspace.md",
    ROOT / "docs/development/workspace.vi.md",
)


def _directories() -> list[Path]:
    return sorted(p for p in TESTS.rglob("*") if p.is_dir() and "__pycache__" not in p.parts)


def _source_files() -> list[Path]:
    files = [ROOT / name for name in SCAN_FILES]
    for name in SCAN_DIRS:
        files.extend(sorted((ROOT / name).rglob("*")))
    return [
        path
        for path in files
        if path.is_file()
        and "__pycache__" not in path.parts
        and "egg-info" not in path.as_posix()
        # Compiled bytecode and binary documentation assets are not source text.
        and path.suffix not in {".pyc", ".svg", ".gif", ".png", ".jpg", ".jpeg", ".webp", ".ico"}
    ]


def _imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
        elif isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
    return [name for name in modules if name.split(".")[0] in {"tests", "tools", "examples"}]


def test_group_membership_is_exact() -> None:
    actual: dict[str, set[str]] = {}
    for path in TESTS.rglob("test_*.py"):
        actual.setdefault(path.parent.relative_to(TESTS).as_posix(), set()).add(path.name)
    expected = {group: set(names) for group, names in MEMBERSHIP.items()}
    assert actual == expected, "update MEMBERSHIP in this contract"


def test_no_stray_entry_below_tests() -> None:
    allowed_dirs = set(MEMBERSHIP) | set(HELPERS) | GROUP_ONLY
    stray: list[str] = []
    for directory in [TESTS, *_directories()]:
        group = directory.relative_to(TESTS).as_posix()
        allowed_files = (
            {"__init__.py", "conftest.py"}
            | set(MEMBERSHIP.get(group, ()))
            | set(HELPERS.get(group, ()))
        )
        for entry in sorted(directory.iterdir()):
            if entry.is_dir():
                if entry.name == "__pycache__":
                    continue
                if entry.relative_to(TESTS).as_posix() not in allowed_dirs:
                    stray.append(f"{group}/{entry.name}/")
            elif entry.name not in allowed_files:
                stray.append(f"{group}/{entry.name}")
    assert stray == []


def test_every_directory_is_a_non_empty_package() -> None:
    for directory in [TESTS, *_directories()]:
        assert (directory / "__init__.py").is_file(), directory
        assert [p.name for p in directory.iterdir() if p.name != "__pycache__"], directory


def test_every_mirror_directory_has_tests() -> None:
    for group, names in MEMBERSHIP.items():
        assert names, group
        assert sorted(p.name for p in (TESTS / group).glob("test_*.py")) == sorted(names)


def test_unit_layout_mirrors_the_runtime_package() -> None:
    unit = TESTS / "unit"
    for entry in sorted(unit.iterdir()):
        if entry.name == "__pycache__":
            continue
        if entry.is_dir():
            package = RUNTIME / entry.name
            assert package.is_dir() or package.with_suffix(".py").is_file(), entry
            for sub in sorted(entry.iterdir()):
                if sub.is_dir() and sub.name != "__pycache__":
                    assert (package / f"{sub.name}.py").is_file() or (
                        package / sub.name
                    ).is_dir(), sub
        elif entry.name.startswith("test_"):
            module = entry.stem[len("test_") :]
            # `test_package.py` is the module for the package itself (`__init__.py`).
            expected = RUNTIME / ("__init__.py" if module == "package" else f"{module}.py")
            assert expected.is_file(), entry


def test_test_module_names_are_descriptive_and_unique() -> None:
    names = sorted(path.name for path in TESTS.rglob("test_*.py"))
    assert [name for name in names if OPAQUE_NAMES.match(name)] == []
    assert len(names) == len(set(names))


def test_first_party_test_imports_resolve() -> None:
    unresolved: list[str] = []
    for path in sorted(TESTS.rglob("*.py")):
        for module in _imported_modules(path):
            target = ROOT.joinpath(*module.split("."))
            if not (target.with_suffix(".py").is_file() or target.is_dir()):
                unresolved.append(f"{path.relative_to(ROOT)}: {module}")
    assert unresolved == []


def test_no_pre_restructure_path_survives() -> None:
    hits: list[str] = []
    for path in _source_files():
        if path in (*LAYOUT_DOCS, Path(__file__)):
            continue
        match = BANNED_REFERENCES.search(path.read_text(encoding="utf-8"))
        if match:
            hits.append(f"{path.relative_to(ROOT)}: {match.group(0)}")
    assert hits == []
