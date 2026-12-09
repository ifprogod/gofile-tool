"""Keep CLI preflight separate from credential persistence and execution."""

import ast
from pathlib import Path


def test_run_delegates_preflight_responsibilities():
    package = Path(__file__).resolve().parents[4] / "src/gofile_tool/cli/engine"
    functions = {}
    for part in sorted(package.glob("*.py")):
        tree = ast.parse(part.read_text())
        functions.update(
            {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
        )
    helpers = {
        "_validate_request_options",
        "_validate_target",
        "_resolve_token",
        "_transfer_password",
        "_open_token_export",
    }
    assert helpers <= functions.keys()
    calls = {
        node.func.id
        for node in ast.walk(functions["run"])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert helpers <= calls
