"""Expiry may permanently delete a folder, so the CLI requires explicit consent."""

from unittest.mock import Mock

from gofile_tool import Gofile
from gofile_tool.cli.engine import run


def test_expiry_needs_confirmation_before_api_call(monkeypatch):
    manage = Mock(return_value={"status": "ok"})
    monkeypatch.setattr(Gofile, "manage", manage)
    args = ["set", "folder", "--attribute", "expiry", "--value", "1800000000"]
    result, code, _ = run(args)
    assert code == 2 and result["error"]["code"] == "INVALID_INPUT"
    manage.assert_not_called()
    assert run(args + ["--yes"])[1] == 0
    assert manage.call_args.kwargs["attribute"] == "expiry"


def test_other_updates_do_not_need_expiry_confirmation(monkeypatch):
    manage = Mock(return_value={"status": "ok"})
    monkeypatch.setattr(Gofile, "manage", manage)
    assert run(["set", "folder", "--attribute", "description", "--value", '"hello"'])[1] == 0
