"""Keep pagination termination policy separate from recursive tree traversal."""

import ast
from pathlib import Path


def test_recursive_walk_calls_explicit_pagination_policy():
    package = Path(__file__).resolve().parents[3] / "src/gofile_tool/api/contents"
    options = ast.parse((package / "options.py").read_text())
    assert "_pagination_terminal" in {
        n.name for n in options.body if isinstance(n, ast.FunctionDef)
    }
    tree = ast.parse((package / "content.py").read_text())
    mixin = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ContentMixin")
    walk = next(n for n in mixin.body if isinstance(n, ast.FunctionDef) and n.name == "walk")
    calls = {
        n.func.id
        for n in ast.walk(walk)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    assert "_pagination_terminal" in calls
