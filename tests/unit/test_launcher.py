import sys

import pytest

from gofile_tool import __version__
from gofile_tool.launcher import entrypoint


@pytest.mark.parametrize("flag", ["--version", "-V", "-v"])
def test_version_fast_path_does_not_import_cli(monkeypatch, capsys, flag):
    monkeypatch.delitem(sys.modules, "gofile_tool.cli", raising=False)
    monkeypatch.setattr(sys, "argv", ["gft", flag])
    with pytest.raises(SystemExit) as exc:
        entrypoint()
    assert exc.value.code == 0
    assert capsys.readouterr().out == f"gft {__version__}\n"
    assert "gofile_tool.cli" not in sys.modules


def test_non_version_arguments_delegate_to_cli(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["gft", "--help"])

    class Delegated(Exception):
        pass

    import gofile_tool.cli

    monkeypatch.setattr(gofile_tool.cli, "entrypoint", lambda: (_ for _ in ()).throw(Delegated()))
    with pytest.raises(Delegated):
        entrypoint()
