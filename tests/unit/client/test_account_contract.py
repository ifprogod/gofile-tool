"""Documented account endpoints; no live calls or real credentials."""

import json
from unittest.mock import Mock, call

import pytest

from gofile_tool import Gofile
from gofile_tool.errors import GofileError

ACCOUNT = "8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e"


def test_account_uses_public_endpoints_and_redacts(monkeypatch):
    client = Gofile(token="synthetic-owner")
    request = Mock(
        side_effect=[
            {"status": "ok", "data": {"id": ACCOUNT}},
            {"status": "ok", "data": {"id": ACCOUNT, "rootFolder": "root", "token": "sensitive"}},
        ]
    )
    monkeypatch.setattr(client, "request", request)
    result = client.manage("account")
    assert request.call_args_list == [
        call("GET", "/accounts/getid", auth=True),
        call("GET", f"/accounts/{ACCOUNT}", auth=True),
    ]
    assert result["data"]["rootFolder"] == "root"
    assert "sensitive" not in json.dumps(result)


@pytest.mark.parametrize(
    "data", [None, {}, {"id": None}, {"id": "../contents"}, {"id": "abc"}, {"id": 10}]
)
def test_account_rejects_bad_identity_without_followup(monkeypatch, data):
    client = Gofile(token="synthetic-owner")
    request = Mock(return_value={"status": "ok", "data": data})
    monkeypatch.setattr(client, "request", request)
    with pytest.raises(GofileError) as exc:
        client.manage("account")
    assert exc.value.code == "SCHEMA_ERROR"
    assert request.call_count == 1


def test_account_detail_error_is_not_hidden(monkeypatch):
    client = Gofile(token="synthetic-owner")
    request = Mock(
        side_effect=[
            {"status": "ok", "data": {"id": ACCOUNT}},
            GofileError("ACCESS_DENIED", "denied"),
        ]
    )
    monkeypatch.setattr(client, "request", request)
    with pytest.raises(GofileError) as exc:
        client.manage("account")
    assert exc.value.code == "ACCESS_DENIED"


def test_reset_token_posts_the_revocation_and_redacts(monkeypatch):
    client = Gofile(token="synthetic-owner")
    request = Mock(
        side_effect=[
            {"status": "ok", "data": {"id": ACCOUNT}},
            {"status": "ok", "data": {"token": "old-secret"}},
        ]
    )
    monkeypatch.setattr(client, "request", request)
    result = client.reset_token()
    assert request.call_args_list == [
        call("GET", "/accounts/getid", auth=True),
        call("POST", f"/accounts/{ACCOUNT}/resettoken", auth=True, json={}),
    ]
    assert "old-secret" not in json.dumps(result)


def test_reset_token_rejects_bad_identity_without_followup(monkeypatch):
    client = Gofile(token="synthetic-owner")
    request = Mock(return_value={"status": "ok", "data": {"id": "abc"}})
    monkeypatch.setattr(client, "request", request)
    with pytest.raises(GofileError) as exc:
        client.reset_token()
    assert exc.value.code == "SCHEMA_ERROR"
    assert request.call_count == 1
