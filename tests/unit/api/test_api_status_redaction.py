"""Unknown server status is untrusted data, not a safe error label."""

import json

import pytest

from gofile_tool import Gofile
from gofile_tool.api.transport import decode_response
from gofile_tool.errors import GofileError
from tests.support.http import Response, network

SYNTHETIC_TOKEN = "synthetic-token-7f81bade2c3e4719"


@pytest.mark.parametrize("status", [f"error-{SYNTHETIC_TOKEN}", "error-unknown"])
def test_unknown_status_is_not_exposed_by_decoder(status):
    with pytest.raises(GofileError) as caught:
        decode_response(Response(payload={"status": status}))
    error = caught.value
    assert error.code == "API_ERROR"
    assert error.http_status == 200
    assert error.api_status is None
    assert status not in json.dumps(error.as_dict())
    assert status not in str(error)


def test_request_does_not_reflect_auth_token_in_unknown_status(monkeypatch):
    client = Gofile(token=SYNTHETIC_TOKEN, auth_mode="api", retries=0)
    session = network(
        monkeypatch, client, [Response(payload={"status": f"error-{SYNTHETIC_TOKEN}"})]
    )
    with pytest.raises(GofileError) as caught:
        client.request("GET", "/synthetic")
    assert caught.value.api_status is None
    assert SYNTHETIC_TOKEN not in json.dumps(caught.value.as_dict())
    assert SYNTHETIC_TOKEN not in str(caught.value)
    assert session.request.call_count == 1


@pytest.mark.parametrize(
    "status, code, retryable",
    [
        ("error-rateLimit", "RATE_LIMIT", True),
        ("error-notPremium", "PREMIUM_REQUIRED", False),
        ("error-token", "ACCESS_DENIED", False),
        ("error-wrongToken", "ACCESS_DENIED", False),
        ("error-accountId", "ACCESS_DENIED", False),
        ("error-notFound", "NOT_FOUND", False),
        ("error-notOwner", "ACCESS_DENIED", False),
        ("error-field", "INVALID_INPUT", False),
        ("error-contentsId", "INVALID_INPUT", False),
        ("error-tags", "INVALID_INPUT", False),
        ("error-rootFolder", "ACCESS_DENIED", False),
        ("error-protectedFolder", "ACCESS_DENIED", False),
    ],
)
def test_known_status_preserves_contract(status, code, retryable):
    with pytest.raises(GofileError) as caught:
        decode_response(Response(payload={"status": status}))
    error = caught.value
    assert (error.code, error.retryable, error.api_status) == (code, retryable, status)
    assert status in str(error)


def test_upload_does_not_reflect_token_in_unknown_status(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.write_bytes(b"synthetic data")
    client = Gofile(token=SYNTHETIC_TOKEN, auth_mode="api", retries=0)
    session = network(monkeypatch, client, [])
    session.post.return_value = Response(payload={"status": f"error-{SYNTHETIC_TOKEN}"})
    with pytest.raises(GofileError) as caught:
        client.upload(str(source))
    assert caught.value.api_status is None
    assert SYNTHETIC_TOKEN not in json.dumps(caught.value.as_dict())
    assert SYNTHETIC_TOKEN not in str(caught.value)
    assert session.post.call_count == 1
