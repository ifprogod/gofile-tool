"""Malformed root-file metadata must fail through the public error contract."""

import pytest

from gofile_tool import Gofile, GofileError


@pytest.mark.parametrize("name", [None, [], {}, 12, "", "../unsafe"])
def test_walk_validates_root_file_name_like_folder_children(monkeypatch, name):
    client = Gofile()
    monkeypatch.setattr(
        client, "info", lambda *args, **kwargs: {"data": {"type": "file", "name": name}}
    )
    with pytest.raises(GofileError) as error:
        client.walk("root")
    assert error.value.code == "UNSAFE_PATH"


def test_download_dry_run_missing_size_is_schema_error(monkeypatch, tmp_path):
    client = Gofile()
    monkeypatch.setattr(client, "walk", lambda *args, **kwargs: [{"name": "file.txt", "id": "a"}])
    with pytest.raises(GofileError) as error:
        client.download("root", tmp_path, dry_run=True)
    assert error.value.code == "SCHEMA_ERROR"


def test_valid_root_file_is_unchanged(monkeypatch):
    client = Gofile()
    item = {"id": "a", "type": "file", "name": "file.txt", "size": 0}
    monkeypatch.setattr(client, "info", lambda *args, **kwargs: {"data": item})
    assert client.walk("root") == [{**item, "_parts": []}]
