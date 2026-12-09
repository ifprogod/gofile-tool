"""SafeStore must preserve fdopen read/create/truncate/append semantics."""

import json

import pytest

from gofile_tool.filesystem import store as module


@pytest.fixture(params=["portable", "platform"])
def storage(tmp_path, monkeypatch, request):
    if request.param == "portable":
        monkeypatch.setattr(module.locks, "ANCHORED", False)
        monkeypatch.setattr(module.store, "ANCHORED", False)
    with module.SafeStore(tmp_path, {"name": "payload"}) as current:
        yield current, tmp_path / "payload"


@pytest.mark.parametrize("mode", ["r", "rt", "rb", "r+", "rt+", "r+t", "rb+", "r+b"])
def test_read_mode_never_creates_missing_file(storage, mode):
    current, path = storage
    with pytest.raises(FileNotFoundError):
        current.open(mode=mode)
    assert not path.exists()


@pytest.mark.parametrize("mode", ["x", "xt", "xb", "x+", "xt+", "x+t", "xb+", "x+b"])
def test_exclusive_mode_never_opens_existing_file(storage, mode):
    current, path = storage
    path.write_bytes(b"preserve me")
    with pytest.raises(FileExistsError):
        current.open(mode=mode)
    assert path.read_bytes() == b"preserve me"


@pytest.mark.parametrize("mode", ["w", "wt", "wb", "w+", "wt+", "w+t", "wb+", "w+b"])
def test_all_write_modes_truncate_verified_leaf(storage, mode):
    current, path = storage
    path.write_bytes(b"old bytes must disappear")
    with current.open(mode=mode) as stream:
        stream.write(b"X" if "b" in mode else "X")
    assert path.read_bytes() == b"X"


@pytest.mark.parametrize("mode", ["a", "at", "ab", "a+", "at+", "a+t", "ab+", "a+b"])
def test_append_stays_at_end_even_after_seek(storage, mode):
    current, path = storage
    path.write_bytes(b"keep")
    with current.open(mode=mode) as stream:
        stream.seek(0)
        stream.write(b"X" if "b" in mode else "X")
    assert path.read_bytes() == b"keepX"


@pytest.mark.parametrize("mode", ["x", "xb", "x+", "xb+"])
def test_exclusive_creation_of_new_file_remains_supported(storage, mode):
    current, path = storage
    with current.open(mode=mode) as stream:
        stream.write(b"new" if "b" in mode else "new")
    assert path.read_bytes() == b"new"


@pytest.mark.parametrize("mode", ["r+", "w+", "a+", "x+", "r+b", "w+b", "a+b", "x+b"])
def test_update_modes_remain_readable_and_writable(storage, mode):
    current, path = storage
    if mode.startswith("r"):
        path.write_bytes(b"before")
    with current.open(mode=mode) as stream:
        assert stream.readable() and stream.writable()
        stream.write(b"data" if "b" in mode else "data")
        stream.seek(0)
        assert stream.read()


def test_download_manifest_recursion_failure_is_treated_as_corrupt(storage, monkeypatch):
    current, _ = storage
    with current.open(".part.json", "wb") as stream:
        stream.write(b"{}")

    def fail_decode(stream):
        raise RecursionError("synthetic decoder recursion limit")

    # Python decoder depth limits differ; assert the error-handling contract,
    # while the worker test separately exercises a real deeply nested manifest.
    monkeypatch.setattr(json, "load", fail_decode)
    assert current.read_manifest() is None
