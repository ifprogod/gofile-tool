import time

import pytest

from gofile_tool import Gofile
from gofile_tool.api.transport import decode_response
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code, trusted_download_url
from tests.support.http import Response


@pytest.mark.parametrize(
    "status,payload,code",
    [
        (500, {}, "NETWORK_ERROR"),
        (429, {}, "RATE_LIMIT"),
        (403, {}, "ACCESS_DENIED"),
        (404, {}, "NOT_FOUND"),
        (200, None, "SCHEMA_ERROR"),
        (200, {"status": "error-unknown"}, "API_ERROR"),
        (200, {"status": {"leak": "token"}}, "API_ERROR"),
    ],
)
def test_http_error_classification(status, payload, code):
    with pytest.raises(GofileError) as e:
        decode_response(Response(status=status, payload=payload))
    assert e.value.code == code


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeout": 0},
        {"timeout": float("nan")},
        {"deadline": float("inf")},
        {"retries": 1.5},
        {"retries": True},
        {"retries": 101},
        {"timeout": "3"},
        {"use_tor": True},
        {"auth_mode": "guess"},
        {"proxy": "http://localhost:bad"},
        {"proxy": "ftp://localhost:20"},
    ],
)
def test_client_configuration_rejected(kwargs):
    with pytest.raises(GofileError):
        Gofile(**kwargs)


@pytest.mark.parametrize("url", ["https://gofile.io:bad/d/abc", "https://[broken/d/abc"])
def test_malformed_url_structured(url):
    with pytest.raises(GofileError):
        normalize_code(url)
    with pytest.raises(GofileError):
        trusted_download_url(url)


@pytest.mark.parametrize("data", [[], ["bad"], {}, {"token": 5}])
def test_guest_schema(monkeypatch, data):
    g = Gofile()
    monkeypatch.setattr(g, "request", lambda *a, **k: {"status": "ok", "data": data})
    with pytest.raises(GofileError) as e:
        g.new_account()
    assert e.value.code == "SCHEMA_ERROR"
    assert "may have been created" in str(e.value)


def test_deadline_cooperative():
    with pytest.raises(GofileError):
        Gofile().remaining(time.monotonic() - 1)


@pytest.mark.parametrize("retry_after", ["bad-date", "Wed, 21 Oct 2015 07:28:00 GMT", "0"])
def test_retry_after_dates(monkeypatch, retry_after):
    monkeypatch.setattr(time, "sleep", lambda n: None)
    Gofile().pause(0, time.monotonic() + 60, retry_after)


@pytest.mark.parametrize("page,page_size", [(0, 100), (1, 0), (1, 1001)])
def test_pagination_input(page, page_size):
    with pytest.raises(GofileError):
        Gofile().info("abc", page=page, page_size=page_size)


@pytest.mark.parametrize("data", [{"type": "unknown"}, None])
def test_content_bad_schema(monkeypatch, data):
    g = Gofile()
    monkeypatch.setattr(g, "request", lambda *a, **k: {"status": "ok", "data": data})
    with pytest.raises(GofileError):
        g.info("abc")


def test_all_exit_codes():
    for name, code in [
        ("INVALID_INPUT", 2),
        ("PASSWORD_REQUIRED", 3),
        ("CONTENT_EXPIRED", 3),
        ("CONTENT_FROZEN", 3),
        ("BUSY", 4),
        ("INTEGRITY_ERROR", 5),
        ("SCHEMA_ERROR", 6),
    ]:
        assert GofileError(name, "message").exit_code == code


def test_retry_without_server_hint(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    Gofile().pause(0, time.monotonic() + 60)
