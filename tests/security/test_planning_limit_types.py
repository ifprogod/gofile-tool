"""SDK planning bounds must reject invalid types before iteration or filesystem I/O."""

from unittest.mock import Mock

import pytest

from gofile_tool import GofileError
from gofile_tool.transfers import upload_plan
from gofile_tool.transfers.planning import select_files

BAD = [True, False, "1", b"1", 1.0, float("nan"), float("inf"), -float("inf"), [], {}]
SELECTION_CASES = [
    (key, value)
    for key in ("min_size", "max_size", "max_files")
    for value in BAD + ([None] if key != "max_size" else [])
]
PLAN_CASES = [
    (key, value)
    for key in ("min_size", "max_size", "max_files", "max_entries", "max_depth")
    for value in BAD + ([None] if key != "max_size" else [])
]


@pytest.mark.parametrize("key,value", SELECTION_CASES)
def test_selection_rejects_invalid_bounds_before_consuming_metadata(key, value):
    def forbidden():
        raise AssertionError("invalid bounds must not consume metadata")
        yield

    with pytest.raises(GofileError) as error:
        select_files(forbidden(), **{key: value})
    assert error.value.code == "INVALID_INPUT"


@pytest.mark.parametrize("key,value", PLAN_CASES)
def test_upload_planning_rejects_invalid_bounds_before_path_access(monkeypatch, key, value):
    path = Mock(side_effect=AssertionError("invalid bounds must not access filesystem"))
    monkeypatch.setattr(upload_plan, "Path", path)
    with pytest.raises(GofileError) as error:
        upload_plan.plan_upload("synthetic-source", **{key: value})
    assert error.value.code == "INVALID_INPUT"
    path.assert_not_called()


def test_valid_integer_boundaries_and_large_integers_remain_supported(tmp_path):
    file = {"name": "empty", "size": 0}
    assert select_files([file], min_size=0, max_size=0, max_files=1) == [file]
    assert select_files([file], max_size=10**400, max_files=10**400) == [file]
    path = tmp_path / "file"
    path.write_bytes(b"")
    assert upload_plan.plan_upload(path, max_entries=1, max_depth=0)["total"] == 1
    assert upload_plan.plan_upload(path, max_entries=10**400, max_depth=10**400)["total"] == 1


@pytest.mark.parametrize("options", [{"min_size": -1}, {"max_files": 0}, {"max_size": -1}])
def test_selection_boundary_failures_rejected_without_input_iteration(options):
    def forbidden():
        raise AssertionError("invalid bounds must be rejected before iteration")
        yield

    with pytest.raises(GofileError) as error:
        select_files(forbidden(), **options)
    assert error.value.code == "INVALID_INPUT"


def test_missing_metadata_size_keeps_legacy_zero_default():
    item = {"name": "empty"}
    assert select_files([item], min_size=0, max_size=0) == [item]


@pytest.mark.parametrize(
    "size", [False, True, -1, 1.0, "1", [], {}, None, float("nan"), float("inf")]
)
def test_bad_metadata_size_is_schema_error_even_when_excluded(size):
    with pytest.raises(GofileError) as error:
        select_files([{"name": "file.txt", "size": size}], exclude="*")
    assert error.value.code == "SCHEMA_ERROR"
