import os
import sys
from types import ModuleType

from gofile_tool import __version__
from gofile_tool.integrations.mcp import console


def test_version_is_fast_and_does_not_import_server_launcher(monkeypatch, capsys):
    name = "gofile_tool.integrations.mcp.launcher"
    monkeypatch.delitem(sys.modules, name, raising=False)
    assert console.main(["--version"]) == 0
    assert capsys.readouterr().out == f"gft-mcp {__version__}\n"
    assert name not in sys.modules


def test_version_broken_pipe_is_quiet(monkeypatch):
    class BrokenStdout:
        def write(self, value):
            raise BrokenPipeError

        def flush(self):
            raise BrokenPipeError

        def fileno(self):
            return 1

    monkeypatch.setattr(console.sys, "stdout", BrokenStdout())
    monkeypatch.setattr(console.os, "dup2", lambda source, target: None)
    monkeypatch.setattr(
        console, "open", lambda *args, **kwargs: open(os.devnull, "w"), raising=False
    )
    assert console.main(["--version"]) == 141


def test_other_arguments_delegate_to_launcher(monkeypatch):
    name = "gofile_tool.integrations.mcp.launcher"
    fake = ModuleType(name)
    received = []
    fake.main = lambda args: received.append(args) or 7
    monkeypatch.setitem(sys.modules, name, fake)
    assert console.main(["--help"]) == 7
    assert received == [["--help"]]
