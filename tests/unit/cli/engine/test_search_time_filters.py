"""Search filters follow the documented public API without live Gofile calls."""

from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from gofile_tool import Gofile
from gofile_tool.cli.engine import run
from gofile_tool.errors import GofileError


def test_search_time_filters_wire(fake_service, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "test-owner")
    _, state = fake_service
    result, code, _ = run(
        [
            "search",
            "source",
            "--query",
            "find",
            "--created-after",
            "100",
            "--created-before",
            "200",
            "--auth-mode",
            "api",
        ]
    )
    assert code == 0 and result["ok"]
    paths = [
        path
        for method, path, _ in state["calls"]
        if method == "GET" and urlsplit(path).path == "/contents/search"
    ]
    assert len(paths) == 1
    query = parse_qs(urlsplit(paths[0]).query)
    assert query["createTimeFrom"] == ["100"] and query["createTimeTo"] == ["200"]


@pytest.mark.parametrize(
    "after,before",
    [(True, None), (-1, None), (1.1, None), (None, True), (None, -1), (None, 1.1), (3, 2)],
)
def test_invalid_time_filters_fail_without_network(monkeypatch, after, before):
    client = Gofile(token="test-owner")
    request = Mock()
    monkeypatch.setattr(client, "request", request)
    with pytest.raises(GofileError) as exc:
        client.manage("search", "folder", query="name", created_after=after, created_before=before)
    assert exc.value.code == "INVALID_INPUT"
    request.assert_not_called()


def test_time_filters_cannot_be_silently_ignored(monkeypatch):
    manage = Mock(return_value={"status": "ok"})
    monkeypatch.setattr(Gofile, "manage", manage)
    result, code, _ = run(["copy", "source", "--destination", "dest", "--created-after", "1"])
    assert code == 2 and result["error"]["code"] == "INVALID_INPUT"
    manage.assert_not_called()


def test_sdk_time_filters_require_search():
    client = Gofile(token="test-owner")
    with pytest.raises(GofileError):
        client.manage("copy", "source", destination="dest", created_after=1)


def test_search_single_time_bound(monkeypatch):
    client = Gofile(token="test-owner")
    request = Mock(return_value={"status": "ok", "data": {}})
    monkeypatch.setattr(client, "request", request)
    client.manage("search", "folder", query="x", created_after=0)
    assert request.call_args.kwargs["params"]["createTimeFrom"] == 0
    assert "createTimeTo" not in request.call_args.kwargs["params"]
    client.manage("search", "folder", query="x", created_before=20)
    assert request.call_args.kwargs["params"]["createTimeTo"] == 20
    assert "createTimeFrom" not in request.call_args.kwargs["params"]


def test_time_filter_cli_rejected_before_export_or_client(monkeypatch, tmp_path):
    client = Mock()
    monkeypatch.setattr("gofile_tool.cli.engine.runner.Gofile", client)
    export = tmp_path / "token"
    result, code, _ = run(["account", "--created-before", "5", "--export-token", str(export)])
    assert code == 2 and result["error"]["code"] == "INVALID_INPUT"
    assert not export.exists()
    client.assert_not_called()


def test_invalid_search_range_fails_before_export_or_client(monkeypatch, tmp_path):
    client = Mock()
    monkeypatch.setattr("gofile_tool.cli.engine.runner.Gofile", client)
    export = tmp_path / "token"
    result, code, _ = run(
        [
            "search",
            "folder",
            "--query",
            "x",
            "--created-after",
            "50",
            "--created-before",
            "10",
            "--export-token",
            str(export),
        ]
    )
    assert code == 2 and result["error"]["code"] == "INVALID_INPUT"
    assert not export.exists()
    client.assert_not_called()
