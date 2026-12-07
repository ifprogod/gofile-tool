"""Copy/import/search must send the documented SHA-256 password, never plaintext."""

import hashlib
from unittest.mock import Mock

import pytest

from gofile_tool import Gofile


@pytest.mark.parametrize("action", ["copy", "import", "search"])
def test_management_password_hash(action, monkeypatch):
    client = Gofile(token="synthetic-owner")
    request = Mock(return_value={"status": "ok", "data": {}})
    monkeypatch.setattr(client, "request", request)
    client.manage(action, "source", destination="dest", query="find", password="sëcret")
    kwargs = request.call_args.kwargs
    payload = kwargs["params" if action == "search" else "json"]
    assert payload["password"] == hashlib.sha256("sëcret".encode()).hexdigest()
    assert "sëcret" not in str(payload)


def test_password_env_is_forwarded_to_management(fake_service, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "synthetic-owner")
    from gofile_tool.cli.engine import run

    _, state = fake_service
    monkeypatch.setenv("TEST_FOLDER_PASSWORD", "synthetic-password")
    envelope, code, _ = run(
        [
            "search",
            "source",
            "--query",
            "find",
            "--auth-mode",
            "api",
            "--password-env",
            "TEST_FOLDER_PASSWORD",
        ]
    )
    assert code == 0 and envelope["ok"]
    from urllib.parse import parse_qs, urlsplit

    calls = [
        path
        for method, path, _ in state["calls"]
        if method == "GET" and urlsplit(path).path == "/contents/search"
    ]
    assert len(calls) == 1
    assert parse_qs(urlsplit(calls[0]).query)["password"] == [
        hashlib.sha256(b"synthetic-password").hexdigest()
    ]


def test_rejects_non_string_password_before_request(monkeypatch):
    from gofile_tool.errors import GofileError

    client = Gofile(token="synthetic-owner")
    request = Mock()
    monkeypatch.setattr(client, "request", request)
    with pytest.raises(GofileError) as error:
        client.manage("search", "source", query="x", password=10)
    assert error.value.code == "INVALID_INPUT"
    request.assert_not_called()
