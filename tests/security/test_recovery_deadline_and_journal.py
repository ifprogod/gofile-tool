"""Behavioral adversarial regressions; no live network or credential creation."""

from unittest.mock import Mock

import pytest

from gofile_tool import GofileError
from gofile_tool.jobs.journal import Journal
from tests.support.http import Response, network


@pytest.mark.parametrize("operation", ["download", "info", "upload", "walk", "request"])
def test_expired_zero_deadline_is_not_replaced(monkeypatch, tmp_path, g, metadata, operation):
    session = network(monkeypatch, g, [Response(payload={"status": "ok", "data": {}})])
    session.post.return_value = Response(payload={"status": "ok", "data": {}})
    monkeypatch.setattr(g, "require_owner", Mock())
    monkeypatch.setattr(g.provider, "get", Mock(return_value="synthetic"))
    source = tmp_path / "input"
    source.write_bytes(b"abc")
    if operation == "download":
        result = g._get_one(metadata, tmp_path, _end=0.0)
        assert result["ok"] is False
        assert result["error"]["code"] == "DEADLINE"
    else:
        with pytest.raises(GofileError) as error:
            if operation == "info":
                g.info("valid", _end=0.0)
            elif operation == "upload":
                g.upload(source, _end=0.0)
            elif operation == "walk":
                g.walk("valid", _end=0.0)
            else:
                g.request("GET", "/contents/valid", end=0.0)
        assert error.value.code == "DEADLINE"
    session.get.assert_not_called()
    session.request.assert_not_called()
    session.post.assert_not_called()


@pytest.mark.parametrize("version", [True, False, 1.0, "1", None, [], {}])
def test_journal_version_is_integer_not_coercible(tmp_path, version):
    with Journal(tmp_path) as journal:
        journal.write({"version": version})
        before = (tmp_path / "state.part.json").read_bytes()
        with pytest.raises(GofileError) as error:
            journal.read()
        assert error.value.code == "INVALID_INPUT"
        assert (tmp_path / "state.part.json").read_bytes() == before
