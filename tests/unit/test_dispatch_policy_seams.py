"""Keep the top-level CLI dispatcher independent of transfer/doctor policy."""

import ast
from pathlib import Path


def test_dispatcher_delegates_download_upload_and_doctor():
    root = Path(__file__).resolve().parents[2]
    tree = ast.parse((root / "src/gofile_tool/cli/commands.py").read_text())
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    helpers = {"_execute_download", "_execute_upload", "_execute_doctor"}
    assert helpers <= functions.keys()
    calls = {
        n.func.id
        for n in ast.walk(functions["execute"])
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    assert helpers <= calls


def test_recursive_public_upload_rejected_before_remote_calls():
    from unittest.mock import Mock

    import pytest

    from gofile_tool import GofileError
    from gofile_tool.cli.commands import execute
    from gofile_tool.cli.parser import build_parser

    client = Mock()
    client.token = "synthetic-owner"
    args = build_parser().parse_args(["upload", "synthetic-source", "--recursive", "--public"])
    with pytest.raises(GofileError) as error:
        execute(client, args, None, {})
    assert error.value.code == "INVALID_INPUT"
    client.upload_tree.assert_not_called()
    client.upload.assert_not_called()
