"""Optional-extra guards: the suite must still run when an extra is not installed.

The project supports Python >= 3.11 and CI installs all extras in its version matrix. Tests still guard
optional imports so reduced local environments can collect and run unrelated tests without them.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TESTS = ROOT / "tests"
RUNTIME = ROOT / "src" / "gofile_tool"

# Runtime extra -> import name of the distribution that provides it.
OPTIONAL_IMPORTS = {
    "mcp": "mcp",
    "browser": "playwright",
    "quickjs": "quickjs",
    "crypto": "cryptography",
    "http2": "httpx",
    "zstd": "zstandard",
    "keyring": "keyring",
}
# Extras that only aggregate or install tooling; tests may import those unconditionally.
TOOLING_EXTRAS = {"all", "dev", "release"}


def _imported_pairs(node: ast.AST, package: str = "") -> list[tuple[str, str]]:
    """`(module, name)` for every binding an import statement could resolve to.

    Relative imports are resolved against `package`, the dotted package the importing module lives
    in (`from .json import Journal` in `jobs/journal/__init__.py` ->
    `gofile_tool.jobs.journal.json`). Without that resolution, a package whose parts hold the
    optional import would look dependency-free.
    """
    if isinstance(node, ast.Import):
        return [(alias.name, "") for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        if node.level == 0:
            return [(node.module or "", alias.name) for alias in node.names]
        base = package.split(".") if package else []
        base = base[: len(base) - (node.level - 1)]
        module = ".".join([*base, *([node.module] if node.module else [])])
        return [(module, alias.name) for alias in node.names]
    return []


def _optional_root(module: str) -> str | None:
    root = module.split(".", 1)[0]
    return root if root in OPTIONAL_IMPORTS.values() else None


def _gofile_candidates(module: str, name: str) -> list[str]:
    if module == "gofile_tool":
        return [f"gofile_tool.{name}"] if name else []
    if not module.startswith("gofile_tool."):
        return []
    return [module, f"{module}.{name}"] if name else [module]


def _runtime_requirements() -> dict[str, set[str]]:
    """Optional imports each gofile_tool module needs at import time (transitively)."""
    direct: dict[str, set[str]] = {}
    edges: dict[str, set[str]] = {}
    for path in sorted(RUNTIME.rglob("*.py")):
        relative = path.relative_to(RUNTIME).with_suffix("")
        parts = list(relative.parts)
        package = ".".join(["gofile_tool", *parts[:-1]])
        if parts[-1] == "__init__":
            parts.pop()
        key = ".".join(["gofile_tool", *parts])
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        needs: set[str] = set()
        targets: set[str] = set()
        for node in tree.body:  # top level only: TYPE_CHECKING and try/except imports are lazy
            for module, name in _imported_pairs(node, package):
                root = _optional_root(module)
                if root is not None:
                    needs.add(root)
                for candidate in _gofile_candidates(module, name):
                    if candidate != key:
                        targets.add(candidate)
                        targets.add(candidate.rsplit(".", 1)[0])
        # The MCP server package uses a literal lazy-export table. Its public
        # `create_server` export resolves to factory.py at attribute access; keep
        # optional-dependency guard checks conservative for test imports of it.
        if key == "gofile_tool.integrations.mcp.server":
            targets.add("gofile_tool.integrations.mcp.server.factory")
        direct[key] = needs
        edges[key] = targets
    resolved: dict[str, set[str]] = {}

    def resolve(key: str, seen: set[str]) -> set[str]:
        if key in resolved:
            return resolved[key]
        if key in seen:  # import cycle: the other branch already resolves it
            return set()
        seen.add(key)
        needs = set(direct.get(key, set()))
        for target in edges.get(key, set()):
            needs |= resolve(target, seen)
        seen.discard(key)
        resolved[key] = needs
        return needs

    return {key: resolve(key, set()) for key in direct}


def _needs(node: ast.AST, requirements: dict[str, set[str]]) -> set[str]:
    needs: set[str] = set()
    for module, name in _imported_pairs(node):
        root = _optional_root(module)
        if root is not None:
            needs.add(root)
        for candidate in _gofile_candidates(module, name):
            needs |= requirements.get(candidate, set())
    return needs


def _guards(body: list[ast.stmt]) -> dict[str, int]:
    """Optional import name -> first line of a `pytest.importorskip("<name>")` statement."""
    found: dict[str, int] = {}
    for node in body:
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and node.value.func.attr == "importorskip"
            and node.value.args
            and isinstance(node.value.args[0], ast.Constant)
            and node.value.args[0].value in OPTIONAL_IMPORTS.values()
        ):
            found.setdefault(str(node.value.args[0].value), node.lineno)
    return found


def _scope_problems(
    label: str, body: list[ast.stmt], requirements: dict[str, set[str]]
) -> list[str]:
    guards = _guards(body)
    first_import: dict[str, int] = {}
    for node in body:
        for needed in _needs(node, requirements):
            first_import.setdefault(needed, node.lineno)
    problems = []
    for needed, line in sorted(first_import.items()):
        if needed not in guards:
            problems.append(f"{label}: imports {needed} at line {line} without a guard")
        elif guards[needed] > line:
            problems.append(
                f"{label}: guard for {needed} at line {guards[needed]} follows its import at line {line}"
            )
    for guarded, line in sorted(guards.items()):
        if guarded not in first_import:
            problems.append(
                f"{label}: guard for {guarded} at line {line} but nothing at this level imports it"
            )
    return problems


def test_every_runtime_extra_is_mapped():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    section = pyproject.split("[project.optional-dependencies]", 1)[1].split("\n[", 1)[0]
    extras = set(re.findall(r"^([A-Za-z0-9_.-]+)\s*=\s*\[", section, re.M))
    assert extras - TOOLING_EXTRAS == set(OPTIONAL_IMPORTS)


def test_runtime_requirement_analysis_sees_the_mcp_server():
    requirements = _runtime_requirements()
    assert requirements["gofile_tool.integrations.mcp.server"] == {"mcp"}
    assert requirements["gofile_tool.integrations.mcp.execution"] == {"mcp"}
    assert requirements["gofile_tool.integrations.mcp.launcher"] == set()


def test_optional_extras_are_unconditionally_available_on_supported_python():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert pyproject.count("playwright>=1.66.0,<2") == 2  # browser extra and the all aggregate
    assert pyproject.count("mcp>=2.4,<2.5") == 2  # MCP extra and the all aggregate
    assert 'requires-python = ">=3.11"' in pyproject


def test_test_modules_guard_every_optional_import():
    requirements = _runtime_requirements()
    problems: list[str] = []
    for path in sorted(TESTS.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        relative = path.relative_to(ROOT).as_posix()
        problems += _scope_problems(relative, tree.body, requirements)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                problems += _scope_problems(f"{relative}:{node.name}", node.body, requirements)
    assert problems == []
