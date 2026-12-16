"""Listing filters are validated, scoped to info and sent only to the API."""

from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from gofile_tool import Gofile
from gofile_tool.cli.engine import run
from gofile_tool.errors import GofileError


def test_cli_info_options_over_loopback(fake_service):
    _, state = fake_service
    result, code, _ = run(
        [
            "info",
            "root",
            "--auth-mode",
            "api",
            "--page",
            "2",
            "--page-size",
            "10",
            "--sort-field",
            "size",
            "--sort-direction",
            "-1",
            "--content-filter",
            "Ảnh holiday",
            "--max-depth",
            "3",
        ]
    )
    assert code == 0 and result["ok"]
    calls = [
        path
        for method, path, _ in state["calls"]
        if method == "GET" and urlsplit(path).path == "/contents/root"
    ]
    assert len(calls) == 1
    assert parse_qs(urlsplit(calls[0]).query) == {
        "page": ["2"],
        "pageSize": ["10"],
        "sortField": ["size"],
        "sortDirection": ["-1"],
        "contentFilter": ["Ảnh holiday"],
        "maxdepth": ["3"],
    }


def test_info_sdk_default_and_explicit_options(monkeypatch):
    client = Gofile(token="test-owner")
    request = Mock(return_value={"status": "ok", "data": {"type": "file"}})
    monkeypatch.setattr(client, "request", request)
    client.info("content")
    assert request.call_args.kwargs["params"] == {
        "page": 1,
        "pageSize": 100,
        "sortField": "name",
        "sortDirection": 1,
    }
    client.info(
        "content",
        page=2,
        page_size=20,
        sort_field="downloads",
        sort_direction=-1,
        content_filter="test",
        max_depth=16,
    )
    assert request.call_args.kwargs["params"] == {
        "page": 2,
        "pageSize": 20,
        "sortField": "downloads",
        "sortDirection": -1,
        "contentFilter": "test",
        "maxdepth": 16,
    }


@pytest.mark.parametrize("field", ["createTime", "name", "size", "downloads", "mimetype"])
def test_all_official_sort_fields(monkeypatch, field):
    client = Gofile(token="test-owner")
    request = Mock(return_value={"status": "ok", "data": {"type": "file"}})
    monkeypatch.setattr(client, "request", request)
    client.info("content", sort_field=field)
    assert request.call_args.kwargs["params"]["sortField"] == field


@pytest.mark.parametrize(
    "kwargs",
    [
        {"sort_field": "garbage"},
        {"sort_field": 1},
        {"sort_field": []},
        {"sort_direction": True},
        {"sort_direction": 0},
        {"sort_direction": "1"},
        {"content_filter": 1},
        {"content_filter": []},
        {"max_depth": True},
        {"max_depth": 0},
        {"max_depth": 17},
        {"max_depth": 1025},
        {"max_depth": 1.1},
    ],
)
def test_invalid_sdk_option_never_calls_network(monkeypatch, kwargs):
    client = Gofile(token="test-owner")
    request = Mock()
    monkeypatch.setattr(client, "request", request)
    with pytest.raises(GofileError) as exc:
        client.info("content", **kwargs)
    assert exc.value.code == "INVALID_INPUT"
    request.assert_not_called()


@pytest.mark.parametrize(
    "options",
    [
        ["--page", "2"],
        ["--page-size", "5"],
        ["--sort-field", "name"],
        ["--sort-direction", "-1"],
        ["--content-filter", "x"],
        ["--max-depth", "3"],
    ],
)
def test_cli_listing_options_rejected_for_download_before_any_side_effect(
    monkeypatch, tmp_path, options
):
    client = Mock()
    monkeypatch.setattr("gofile_tool.cli.engine.runner.Gofile", client)
    export = tmp_path / "token"
    result, code, _ = run(["download", "content", "--export-token", str(export), *options])
    assert code == 2 and result["error"]["code"] == "INVALID_INPUT"
    assert not export.exists()
    client.assert_not_called()


@pytest.mark.parametrize(
    "options",
    [["--page", "0"], ["--page-size", "1001"], ["--max-depth", "17"], ["--max-depth", "1025"]],
)
def test_invalid_cli_info_before_side_effect(monkeypatch, tmp_path, options):
    client = Mock()
    monkeypatch.setattr("gofile_tool.cli.engine.runner.Gofile", client)
    export = tmp_path / "token"
    result, code, _ = run(["info", "content", "--export-token", str(export), *options])
    assert code == 2 and result["error"]["code"] == "INVALID_INPUT"
    assert not export.exists()
    client.assert_not_called()


@pytest.mark.parametrize("kwargs", [{"page": None}, {"page_size": None}])
def test_none_pagination_does_not_regress_legacy_validation(monkeypatch, kwargs):
    client = Gofile(token="test-owner")
    request = Mock()
    monkeypatch.setattr(client, "request", request)
    with pytest.raises(GofileError) as exc:
        client.info("content", **kwargs)
    assert exc.value.code == "INVALID_INPUT"
    request.assert_not_called()
