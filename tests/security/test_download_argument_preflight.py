"""Invalid download arguments must not request remote listings or create output paths."""

from unittest.mock import Mock

import pytest

from gofile_tool import GofileError
from tests.security.test_planning_limit_types import SELECTION_CASES


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("key,value", SELECTION_CASES)
def test_invalid_selection_is_rejected_before_remote_listing(
    g, monkeypatch, tmp_path, key, value, dry_run
):
    walk = Mock(return_value=[])
    monkeypatch.setattr(g, "walk", walk)
    output = tmp_path / "must-not-exist"
    with pytest.raises(GofileError) as error:
        g.download("synthetic-id", output, dry_run=dry_run, **{key: value})
    assert error.value.code == "INVALID_INPUT"
    walk.assert_not_called()
    assert not output.exists()


@pytest.mark.parametrize("dry_run", [False, True])
def test_boolean_worker_count_is_rejected_before_remote_listing(g, monkeypatch, tmp_path, dry_run):
    walk = Mock(return_value=[])
    monkeypatch.setattr(g, "walk", walk)
    with pytest.raises(GofileError) as error:
        g.download("synthetic-id", tmp_path / "out", workers=True, dry_run=dry_run)
    assert error.value.code == "INVALID_INPUT"
    walk.assert_not_called()


def test_valid_default_arguments_preserve_listing_and_empty_dry_run(g, monkeypatch, tmp_path):
    walk = Mock(return_value=[])
    monkeypatch.setattr(g, "walk", walk)
    assert g.download("synthetic-id", tmp_path / "out", dry_run=True) == []
    walk.assert_called_once()
    assert not (tmp_path / "out").exists()
