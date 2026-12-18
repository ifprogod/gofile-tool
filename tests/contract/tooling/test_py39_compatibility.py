"""Guard Python 3.9 runtime annotation compatibility across all first-party modules."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _has_future_annotations(tree: ast.Module) -> bool:
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            if any(alias.name == "annotations" for alias in node.names):
                return True
    return False


def _iter_evaluated_annotations(tree: ast.Module):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.returns is not None:
                yield node.returns
            for arg in (
                *node.args.posonlyargs,
                *node.args.args,
                *node.args.kwonlyargs,
                *([node.args.vararg] if node.args.vararg else []),
                *([node.args.kwarg] if node.args.kwarg else []),
            ):
                if arg.annotation is not None:
                    yield arg.annotation
        elif isinstance(node, ast.AnnAssign) and node.annotation is not None:
            yield node.annotation


def test_first_party_modules_avoid_py310_runtime_union_in_annotations():
    """PEP 604 `X | Y` crashes on Python 3.9 unless postponed annotations are active."""
    offenders = []
    for folder in ("src/gofile_tool", "tools", "examples"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            # The optional MCP integration requires Python >= 3.10 in pyproject.toml.
            if "integrations/mcp" in path.as_posix():
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            if _has_future_annotations(tree):
                continue
            for ann in _iter_evaluated_annotations(tree):
                offenders.extend(
                    f"{path.relative_to(ROOT)}:{sub.lineno}"
                    for sub in ast.walk(ann)
                    if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr)
                )
    assert offenders == []


def test_ruff_enforces_fa102_for_py39_target():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'target-version = "py39"' in pyproject
    assert '"FA102"' in pyproject
