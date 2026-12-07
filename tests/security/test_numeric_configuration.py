"""Malformed SDK numbers fail locally with stable structured errors, not crashes."""

import pytest

from gofile_tool import Gofile, GofileError
from gofile_tool.transfers.limiter import BandwidthLimiter


@pytest.mark.parametrize("field", ["timeout", "deadline", "limit_rate"])
@pytest.mark.parametrize("value", [True, False, 10**400, -(10**400)])
def test_sdk_rejects_boolean_and_unrepresentable_numbers(field, value):
    with pytest.raises(GofileError) as exc:
        Gofile(token="synthetic-owner", auth_mode="api", **{field: value})
    assert exc.value.code == "INVALID_INPUT"


@pytest.mark.parametrize("rate", [True, False, 10**400, -(10**400)])
def test_direct_limiter_rejects_invalid_numbers(rate):
    with pytest.raises(GofileError) as exc:
        BandwidthLimiter(rate)
    assert exc.value.code == "INVALID_INPUT"


@pytest.mark.parametrize("field", ["timeout", "deadline", "limit_rate"])
@pytest.mark.parametrize("value", [0.25, 1, 1.5, 10**100])
def test_existing_finite_positive_values_are_preserved(field, value):
    client = Gofile(token="synthetic-owner", auth_mode="api", **{field: value})
    assert (client.limiter.rate if field == "limit_rate" else getattr(client, field)) == value


def test_zero_bandwidth_still_means_unlimited():
    assert BandwidthLimiter(0).rate == 0
    assert Gofile(token="synthetic-owner", auth_mode="api", limit_rate=0).limiter.rate == 0
