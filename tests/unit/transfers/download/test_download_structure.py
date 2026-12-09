"""Protocol framing and persistence have separate audited boundaries."""

import ast
from pathlib import Path


def test_transfer_delegates_protocol_boundaries():
    package = Path(__file__).resolve().parents[4] / "src/gofile_tool/transfers/download_worker"
    functions = {}
    for part in ("http.py", "transfer.py"):
        tree = ast.parse((package / part).read_text())
        functions.update(
            {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
        )
    helpers = {"_metadata", "_follow_redirects", "_response_range", "_write_chunks"}
    assert helpers <= functions.keys()
    calls = {
        node.func.id
        for node in ast.walk(functions["transfer_one"])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert helpers <= calls
