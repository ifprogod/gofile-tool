"""Transport replay policy for guest-account creation and mutations, and API status labels."""

from unittest.mock import Mock

import pytest

from gofile_tool import GofileError
from gofile_tool.api.transport import decode_response
from tests.support.http import Response, network


def test_decode_response_unrecognized_status_is_not_labeled_non_json():
    with pytest.raises(GofileError) as error:
        decode_response(Response(status=200, payload={"status": "weird", "data": {}}))
    assert error.value.code == "API_ERROR"
    assert "unrecognized status" in str(error.value)
    assert "non-JSON" not in str(error.value)


def test_decode_response_non_json_body_still_labeled():
    with pytest.raises(GofileError) as error:
        decode_response(Response(status=200, payload=None))
    assert "non-JSON" in str(error.value)


def test_account_minting_uncertain_failure_is_not_replayed(monkeypatch, g):
    g.retries = 2
    g.token = None
    s = network(
        monkeypatch,
        g,
        [
            Response(status=500, payload={"status": "error"}),
            Response(payload={"status": "ok", "data": {"token": "fresh", "rootFolder": "r"}}),
        ],
    )
    pause = Mock()
    monkeypatch.setattr(g, "pause", pause)
    with pytest.raises(GofileError, match="may have been created") as error:
        g.new_account()
    assert error.value.retryable is False
    assert g.token is None
    assert s.request.call_count == 1
    pause.assert_not_called()


def test_email_registration_is_never_replayed_even_when_guest_retries_are_enabled(monkeypatch, g):
    g.retries = 3
    g.retry_guest = True
    session = network(monkeypatch, g, [Response(status=500, payload={"status": "error"})])
    monkeypatch.setattr(g, "pause", Mock())
    with pytest.raises(GofileError, match="sign-in email may already have been sent") as error:
        g.create_account("test@example.com")
    assert error.value.retryable is False
    assert session.request.call_count == 1


def test_post_mutation_still_never_replayed(monkeypatch, g):
    g.retries = 5
    s = network(monkeypatch, g, [Response(status=500, payload={"status": "error"})])
    with pytest.raises(GofileError):
        g.request("POST", "/contents/createFolder", json={})
    assert s.request.call_count == 1


def test_ambiguous_unauthorized_message_does_not_claim_entitlement_or_content_exists():
    with pytest.raises(GofileError) as error:
        decode_response(Response(status=401, payload={"status": "error-notPremium"}))
    assert error.value.code == "ACCESS_DENIED"
    assert "does not confirm whether the content ID exists" in str(error.value)
    assert "requires a different account tier" not in str(error.value)
