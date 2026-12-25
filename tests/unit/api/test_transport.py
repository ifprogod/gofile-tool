import re
import secrets
import time
from unittest.mock import Mock

import pytest

from gofile_tool import core
from gofile_tool.errors import GofileError
from tests.support.http import Response, network

TOKEN = "test-token-not-a-real-secret"


def test_rate_limit_200_retries(monkeypatch, g):
    g.retries = 1
    g.auth_mode = "api"
    s = network(
        monkeypatch,
        g,
        [
            Response(payload={"status": "error-rateLimit"}),
            Response(payload={"status": "ok", "data": {}}),
        ],
    )
    pause = Mock()
    monkeypatch.setattr(g, "pause", pause)
    assert g.request("GET", "/test")["status"] == "ok"
    assert s.request.call_count == 2
    pause.assert_called_once()


def test_ambiguous_401_is_not_misdiagnosed_or_retried(monkeypatch, g):
    g.retries = 5
    s = network(monkeypatch, g, [Response(status=401, payload={"status": "error-notPremium"})])
    with pytest.raises(GofileError, match="does not confirm") as e:
        g.request("GET", "/test")
    assert e.value.code == "ACCESS_DENIED"
    assert e.value.api_status == "error-notPremium"
    assert s.request.call_count == 1


def test_mutation_never_replayed(monkeypatch, g):
    g.retries = 5
    s = network(monkeypatch, g, [Response(status=500, payload={"status": "error"})])
    with pytest.raises(GofileError):
        g.request("DELETE", "/contents")
    assert s.request.call_count == 1


def test_proxy_exclusive():
    g = core.Gofile(proxy="socks5h://127.0.0.1:9050")
    with g.session() as s:
        assert s.trust_env is False
        assert s.proxies["https"] == g.proxy


def test_browser_provider_fail_closed(monkeypatch, g):
    provider = Mock()
    provider.get.side_effect = GofileError("WEBSITE_TOKEN_UNAVAILABLE", "missing browser")
    g.provider = provider
    s = network(monkeypatch, g, [])
    with pytest.raises(GofileError):
        g.info("abc")
    s.request.assert_not_called()


def test_retry_after_deadline(g):

    with pytest.raises(GofileError) as e:
        g.pause(0, time.monotonic() + 1, "120")
    assert e.value.code == "DEADLINE"


@pytest.mark.parametrize(
    "exception_type,category",
    [
        ("ProxyError", "proxy connection error"),
        ("SSLError", "TLS error"),
        ("ConnectTimeout", "connection timeout"),
        ("ReadTimeout", "read timeout"),
        ("ConnectionError", "connection error"),
        ("Timeout", "timeout"),
        ("RequestException", "request error"),
    ],
)
def test_network_error_diagnostics_are_categorized_and_redacted(
    monkeypatch, g, exception_type, category
):
    import requests

    exception = getattr(requests.exceptions, exception_type)(
        "https://user:secret@example.invalid/path?token=secret"
    )
    s = network(monkeypatch, g, [exception])
    with pytest.raises(GofileError) as error:
        g.request("GET", "/test")
    assert error.value.code == "NETWORK_ERROR"
    assert error.value.retryable is True
    assert category in str(error.value)
    assert "secret" not in str(error.value)
    assert "example.invalid" not in str(error.value)
    assert s.request.call_count == 1


def test_malformed_retry_after_is_logged_without_header_contents(monkeypatch, caplog, g):

    sleeps = []
    monkeypatch.setattr(secrets, "randbelow", lambda limit: limit // 2)
    monkeypatch.setattr(time, "sleep", sleeps.append)
    g.pause(0, time.monotonic() + 60, "bad-header-private-value")
    assert sleeps == [1.5]
    assert "malformed Retry-After" in caplog.text
    assert "private-value" not in caplog.text


@pytest.mark.parametrize("status", ["error-owner", "error-notOwner", "error-limits"])
@pytest.mark.parametrize("http_status", [200, 401, 403, 429, 503])
def test_documented_owner_and_quota_errors_are_nonretryable(monkeypatch, g, status, http_status):
    g.retries = 3
    session = network(monkeypatch, g, [Response(status=http_status, payload={"status": status})])
    with pytest.raises(GofileError) as error:
        g.request("GET", "/test")
    assert error.value.code == "ACCESS_DENIED"
    assert error.value.api_status == status
    assert error.value.retryable is False
    assert error.value.exit_code == 3
    assert session.request.call_count == 1


def test_website_token_window_mismatch_resends_adjacent_windows(monkeypatch, g):
    g.retries = 0
    provider = Mock()
    provider.get.side_effect = ["wt-current", "wt-minus", "wt-plus"]
    g.provider = provider
    s = network(
        monkeypatch,
        g,
        [
            Response(status=401, payload={"status": "error-notPremium"}),
            Response(status=401, payload={"status": "error-notPremium"}),
            Response(payload={"status": "ok", "data": {}}),
        ],
    )
    assert g.request("GET", "/test", website=True)["status"] == "ok"
    assert s.request.call_count == 3
    assert provider.get.call_count == 3
    assert provider.get.call_args_list[1].kwargs["window_offset"] == -1
    assert provider.get.call_args_list[2].kwargs["window_offset"] == 1
    assert provider.invalidate.call_count == 2


def test_website_token_window_retry_exhausts_before_failing(monkeypatch, g):
    g.retries = 0
    provider = Mock()
    provider.get.return_value = "wt"
    g.provider = provider
    s = network(
        monkeypatch,
        g,
        [Response(status=401, payload={"status": "error-notPremium"})] * 3,
    )
    with pytest.raises(GofileError) as error:
        g.request("GET", "/test", website=True)
    assert error.value.code == "ACCESS_DENIED"
    assert error.value.api_status == "error-notPremium"
    assert s.request.call_count == 3
    assert provider.get.call_count == 3
    assert provider.invalidate.call_count == 2


@pytest.mark.parametrize("failure", ["timeout", "unavailable"])
def test_guest_account_creation_is_never_automatically_replayed(monkeypatch, g, failure):
    import requests

    g.token = None
    g.retries = 3
    response = (
        requests.ReadTimeout("synthetic-no-secret")
        if failure == "timeout"
        else Response(status=503, payload={"status": "error"})
    )
    session = network(monkeypatch, g, [response])
    with pytest.raises(GofileError) as error:
        g.new_account()
    assert session.request.call_count == 1
    assert error.value.retryable is False
    assert "may have been created" in str(error.value)
    assert g.token is None


def test_error_limits_hint_names_quota_and_points_at_gft_quota(monkeypatch, g):
    g.retries = 3
    s = network(monkeypatch, g, [Response(status=403, payload={"status": "error-limits"})])
    with pytest.raises(GofileError, match="quota exceeded") as e:
        g.request("GET", "/test")
    assert e.value.code == "ACCESS_DENIED"
    assert e.value.api_status == "error-limits"
    assert "gft quota" in str(e.value)
    assert s.request.call_count == 1


def test_notfound_hint_offers_the_manual_web_fallback(monkeypatch, g):
    g.retries = 3
    s = network(monkeypatch, g, [Response(status=404, payload={"status": "error-notFound"})])
    with pytest.raises(GofileError, match="nothing at that ID") as e:
        g.request("GET", "/test")
    assert e.value.code == "NOT_FOUND"
    assert e.value.api_status == "error-notFound"
    message = str(e.value)
    # Match with a regex: CodeQL reads a bare literal `in` test as URL sanitization.
    assert re.search(r"https://gofile\.io/d/CONTENT_ID", message)
    assert "gft tree --json" in message
    assert s.request.call_count == 1


def test_plain_404_without_a_json_body_gets_the_same_fallback(monkeypatch, g):
    g.retries = 3
    s = network(monkeypatch, g, [Response(status=404, payload=None)])
    with pytest.raises(GofileError, match="nothing at that ID") as e:
        g.request("GET", "/test")
    assert e.value.code == "NOT_FOUND"
    assert e.value.api_status is None
    assert s.request.call_count == 1


def test_field_hint_points_at_schema_and_the_web_ui(monkeypatch, g):
    g.retries = 3
    s = network(monkeypatch, g, [Response(status=400, payload={"status": "error-field"})])
    with pytest.raises(GofileError, match="rejected a value") as e:
        g.request("GET", "/test")
    assert e.value.code == "INVALID_INPUT"
    assert e.value.api_status == "error-field"
    assert "gft schema" in str(e.value)
    assert re.search(r"https://gofile\.io to perform this one operation", str(e.value))
    assert s.request.call_count == 1


def test_notpremium_hint_names_premium_only_operations(monkeypatch, g):
    g.retries = 3
    s = network(monkeypatch, g, [Response(status=401, payload={"status": "error-notPremium"})])
    with pytest.raises(GofileError, match="Premium-only") as e:
        g.request("GET", "/test")
    assert e.value.code == "ACCESS_DENIED"
    assert "does not confirm" in str(e.value)
    assert s.request.call_count == 1
