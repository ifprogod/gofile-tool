"""Transfer orchestration delegates access, partial identity and status policy."""

import ast
from pathlib import Path


def test_download_policy_seams_are_explicit_and_called():
    root = Path(__file__).resolve().parents[4]
    package = root / "src/gofile_tool/transfers/download_worker"
    functions = {}
    for part in ("http.py", "transfer.py"):
        tree = ast.parse((package / part).read_text())
        functions.update({n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)})
    helpers = {"_assert_access", "_prepare_partial", "_download_status_complete"}
    assert helpers <= functions.keys()
    calls = {
        n.func.id
        for n in ast.walk(functions["transfer_one"])
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    assert helpers <= calls


def test_frozen_content_rejected_before_network_or_storage(g, metadata, tmp_path, monkeypatch):
    from tests.support.http import Response, network

    metadata["isFrozen"] = True
    session = network(monkeypatch, g, [Response()])
    result = g._get_one(metadata, tmp_path)
    assert result["error"]["code"] == "CONTENT_FROZEN"
    session.get.assert_not_called()
    assert list(tmp_path.iterdir()) == []


def test_partial_identity_mismatch_removes_partial_before_manifest_write():
    from unittest.mock import Mock, call

    from gofile_tool.transfers.download_worker import _prepare_partial

    store = Mock()
    store.size.return_value = 2
    store.read_manifest.return_value = {"id": "old", "size": 3, "md5": None}
    identity = {"id": "new", "size": 3, "md5": None}
    _prepare_partial(store, ".part", identity, 3, True)
    assert store.method_calls == [
        call.size(".part"),
        call.read_manifest(),
        call.remove(".part"),
        call.write_manifest(identity),
    ]
