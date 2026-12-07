"""Example scripts are import-safe and handle failures without network fixtures."""

import importlib.util
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from examples import python_client
from gofile_tool import GofileError

ROOT = Path(__file__).resolve().parents[2]


def load_example(name):
    path = ROOT / "examples" / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_example_success_and_no_import_side_effect(monkeypatch, capsys):
    process = Mock(
        return_value=SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {"ok": True, "data": {"files": [{"ok": True, "path": "downloads/file.txt"}]}}
            ),
        )
    )
    monkeypatch.setattr(subprocess, "run", process)
    module = load_example("cli_download.py")
    process.assert_not_called()
    assert module.main(["CODE", "--output", "downloads"]) == 0
    assert json.loads(capsys.readouterr().out) == ["downloads/file.txt"]
    assert process.call_args.kwargs["timeout"] == 130


@pytest.mark.parametrize("error,code", [(OSError(), 6), (subprocess.TimeoutExpired("gft", 130), 4)])
def test_cli_example_execution_errors(monkeypatch, error, code):
    module = load_example("cli_download.py")
    monkeypatch.setattr(module.subprocess, "run", Mock(side_effect=error))
    assert module.main(["CODE"]) == code


@pytest.mark.parametrize(
    "status,body,expected",
    [
        (3, '{"ok":false}', 3),
        (-9, '{"ok":false}', 6),
        (0, '{"ok":false}', 6),
        (0, "not JSON", 6),
        (0, "[]", 6),
        (0, '{"ok":true}', 6),
        (0, '{"ok":true,"data":{"files":{}}}', 6),
        (0, '{"ok":true,"data":{"files":[{"ok":false}]}}', 6),
        (0, '{"ok":true,"data":{"files":[{"ok":true,"path":3}]}}', 6),
    ],
)
def test_cli_example_response_validation(monkeypatch, status, body, expected):
    module = load_example("cli_download.py")
    monkeypatch.setattr(
        module.subprocess, "run", Mock(return_value=SimpleNamespace(returncode=status, stdout=body))
    )
    assert module.main(["CODE"]) == expected


def test_sdk_example(monkeypatch, capsys):
    module = load_example("python_client.py")
    client = Mock()
    client.info.return_value = {"data": {"id": "CODE", "name": "example"}}
    monkeypatch.setattr(module, "Gofile", Mock(return_value=client))
    assert module.main(["CODE"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == "CODE"
    client.info.side_effect = GofileError("ACCESS_DENIED", "sensitive diagnostic")
    assert module.main(["CODE"]) == 3
    assert "sensitive diagnostic" not in capsys.readouterr().err


@pytest.mark.parametrize("metadata", [{}, {"id": "fixture"}, {"id": 1, "name": "file"}])
def test_python_example_handles_incomplete_metadata_without_traceback(
    monkeypatch, capsys, metadata
):
    class Client:
        def __init__(self, **_kwargs):
            pass

        def info(self, _content):
            return {"data": metadata}

    monkeypatch.setattr(python_client, "Gofile", Client)
    assert python_client.main(["fixture"]) == 6
    output = capsys.readouterr()
    assert output.out == ""
    assert json.loads(output.err) == {"error": "SCHEMA_ERROR"}


def test_python_example_reports_valid_metadata(monkeypatch, capsys):
    class Client:
        def __init__(self, **_kwargs):
            pass

        def info(self, _content):
            return {"data": {"id": "fixture", "name": "file.txt"}}

    monkeypatch.setattr(python_client, "Gofile", Client)
    assert python_client.main(["fixture"]) == 0
    output = capsys.readouterr()
    assert json.loads(output.out) == {"id": "fixture", "name": "file.txt"}
    assert output.err == ""
