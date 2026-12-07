"""Exercise both inclusive endpoints of the advertised worker interval."""

from unittest.mock import Mock

import pytest

from gofile_tool import Gofile, GofileError


@pytest.mark.parametrize("workers", [1, 32, 256, 1024])
def test_documented_worker_boundaries_are_accepted(workers, tmp_path):
    client = Gofile(token="synthetic-owner", auth_mode="api")
    client.walk = Mock(return_value=[])
    assert client.download("fixture", tmp_path, workers=workers, dry_run=True) == []


@pytest.mark.parametrize("workers", [0, 1025])
def test_outside_worker_bounds_rejected_before_network(workers, tmp_path):
    client = Gofile(token="synthetic-owner", auth_mode="api")
    client.walk = Mock()
    with pytest.raises(GofileError, match="workers"):
        client.download("fixture", tmp_path, workers=workers, dry_run=True)
    client.walk.assert_not_called()
