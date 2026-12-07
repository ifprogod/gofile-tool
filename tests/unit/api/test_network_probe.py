from unittest.mock import Mock

import pytest
import requests

from gofile_tool import core
from gofile_tool.api.network_probe import probe_endpoints
from gofile_tool.cli.engine import run
from tests.support.http import Response


def test_probes_fixed_endpoints_without_credentials_or_following_redirects(monkeypatch):
    client = core.Gofile(token="secret", retries=0)
    session = Mock()
    session.__enter__ = Mock(return_value=session)
    session.__exit__ = Mock(return_value=False)
    session.request.side_effect = [Response(status=200), Response(status=429), Response(status=403)]
    monkeypatch.setattr(client, "session", lambda: session)
    checks = probe_endpoints(client)
    assert [c["http_status"] for c in checks] == [200, 429, 403]
    assert all(c["reachable"] for c in checks)
    for call in session.request.call_args_list:
        assert call.args[0] == "HEAD"
        assert call.kwargs["allow_redirects"] is False
        assert "secret" not in str(call)
        assert "headers" not in call.kwargs


def test_probe_proxy_failure_redacted_and_no_direct_fallback(monkeypatch):
    client = core.Gofile(proxy="http://u:secret@localhost:1234", retries=0)
    session = Mock()
    session.__enter__ = Mock(return_value=session)
    session.__exit__ = Mock(return_value=False)
    session.request.side_effect = requests.exceptions.ProxyError("secret")
    monkeypatch.setattr(client, "session", lambda: session)
    checks = probe_endpoints(client)
    assert len(checks) == 3 and session.request.call_count == 3
    assert all(not c["reachable"] and "proxy connection error" in c["error"] for c in checks)
    assert "secret" not in str(checks)


def test_network_only_does_not_create_account_or_provider(monkeypatch):
    from gofile_tool.cli import commands

    fake = Mock()
    fake.proxy = None
    fake.deadline = 60
    fake.session.side_effect = requests.exceptions.ConnectionError("secret")
    args = Mock(
        cmd="doctor",
        auth_mode="browser",
        browser_no_sandbox=False,
        network_only=True,
        network_strict=False,
    )
    result = commands.execute(fake, args, None, {})
    assert len(result["network_checks"]) == 3
    fake.new_account.assert_not_called()
    fake.provider.get.assert_not_called()
    assert "secret" not in str(result)


@pytest.mark.parametrize(
    "argv",
    [
        ["download", "abc", "--network-only"],
        ["doctor", "abc", "--network-only"],
        ["doctor", "--network-only", "--export-token", "test-token"],
    ],
)
def test_network_only_rejects_incompatible_flags(argv):
    envelope, code, _ = run(argv)
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"


def test_probe_auth_suppresses_netrc(monkeypatch):
    from gofile_tool.api.network_probe import _NoAuth

    netrc = Mock(return_value=("secret", "secret"))
    monkeypatch.setattr(requests.sessions, "get_netrc_auth", netrc)
    with requests.Session() as session:
        prepared = session.prepare_request(
            requests.Request("HEAD", "https://api.gofile.io/", auth=_NoAuth())
        )
    netrc.assert_not_called()
    assert "Authorization" not in prepared.headers


def test_probe_stops_after_deadline_without_connecting(monkeypatch):
    from gofile_tool.errors import GofileError

    client = core.Gofile(retries=0)
    session = Mock()
    session.__enter__ = Mock(return_value=session)
    session.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(client, "session", lambda: session)

    def deadline(_end):
        raise GofileError("DEADLINE", "deadline reached")

    monkeypatch.setattr(client, "remaining", deadline)
    assert probe_endpoints(client) == [
        {
            "endpoint": "website",
            "reachable": False,
            "http_status": None,
            "error": "Deadline exceeded",
        }
    ]
    session.request.assert_not_called()


def test_probe_does_not_swallow_unexpected_gofile_error(monkeypatch):
    from gofile_tool.errors import GofileError

    client = core.Gofile(retries=0)
    session = Mock()
    session.__enter__ = Mock(return_value=session)
    session.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(client, "session", lambda: session)

    def fail(_end):
        raise GofileError("CANCELLED", "cancelled")

    monkeypatch.setattr(client, "remaining", fail)
    with pytest.raises(GofileError) as error:
        probe_endpoints(client)
    assert error.value.code == "CANCELLED"
    session.request.assert_not_called()


@pytest.mark.parametrize(
    "checks,code",
    [
        ([{"endpoint": "website", "reachable": False}], 4),
        ([{"endpoint": "website", "reachable": True}], 4),
        ([{"reachable": True}, {"reachable": False}, {"reachable": True}], 4),
        ([{"reachable": True}, {"reachable": True}, {"reachable": True}], 0),
    ],
)
def test_network_strict_reports_failure_and_retains_checks(monkeypatch, checks, code):
    from gofile_tool.api import network_probe

    monkeypatch.setattr(network_probe, "probe_endpoints", lambda client: checks)
    envelope, actual, _ = run(["doctor", "--network-only", "--network-strict", "--json"])
    assert actual == code
    assert envelope["data"]["network_checks"] == checks
    if code:
        assert not envelope["ok"]
        assert envelope["error"]["code"] == "NETWORK_ERROR"
    else:
        assert envelope["ok"]


def test_network_strict_requires_network_only():
    envelope, code, _ = run(["doctor", "--network-strict", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"


def test_network_default_preserves_success_for_unreachable(monkeypatch):
    from gofile_tool.api import network_probe

    checks = [{"endpoint": "website", "reachable": False}]
    monkeypatch.setattr(network_probe, "probe_endpoints", lambda client: checks)
    envelope, code, _ = run(["doctor", "--network-only", "--json"])
    assert code == 0 and envelope["ok"]
    assert envelope["data"]["network_checks"] == checks
