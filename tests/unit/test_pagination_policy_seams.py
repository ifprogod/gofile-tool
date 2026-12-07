"""Keep pagination termination policy separate from recursive tree traversal."""

import ast
from pathlib import Path


def test_recursive_walk_calls_explicit_pagination_policy():
    root = Path(__file__).resolve().parents[2]
    tree = ast.parse((root / "src/gofile_tool/api/contents.py").read_text())
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert "_pagination_terminal" in functions
    mixin = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ContentMixin")
    walk = next(n for n in mixin.body if isinstance(n, ast.FunctionDef) and n.name == "walk")
    calls = {
        n.func.id
        for n in ast.walk(walk)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    assert "_pagination_terminal" in calls
