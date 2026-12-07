"""Profiler uses generated loopback data and retains explicit measurement scope."""

import pytest

from tools.quality.profile_local_download import profile_local


def test_local_profile_records_runtime_calls_and_verified_output():
    result = profile_local([1], 1)
    assert result["network_scope"] == "loopback fixture only"
    assert result["profiler_overhead_included"] is True
    assert result["measurement"]["results"][0]["sha256_verified"] is True
    assert result["top_runtime_functions"]
    assert all("gofile_tool" in entry["file_name"] for entry in result["top_runtime_functions"])


@pytest.mark.parametrize("multipliers,repetitions", [([0], 1), ([1001], 1), ([1], 0), ([], 1)])
def test_local_profile_rejects_unbounded_or_empty_inputs(multipliers, repetitions):
    with pytest.raises(ValueError, match="bounded"):
        profile_local(multipliers, repetitions)
