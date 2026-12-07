"""A planned file or sidecar cannot also be another file's directory."""

import pytest

from gofile_tool import Gofile, GofileError


@pytest.mark.parametrize("folder", ["report", "REPORT.PART", "report.part.json"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("dry_run", [False, True])
def test_file_or_sidecar_conflicting_with_directory_is_rejected(
    monkeypatch, tmp_path, folder, reverse, dry_run
):
    client = Gofile()
    files = [
        {"id": "a", "name": "Report", "size": 1, "_parts": ["nested"]},
        {"id": "b", "name": "leaf", "size": 1, "_parts": ["nested", folder]},
    ]
    if reverse:
        files.reverse()
    monkeypatch.setattr(client, "walk", lambda *args, **kwargs: files)
    root = tmp_path / "output"
    with pytest.raises(GofileError) as error:
        client.download("root", root, dry_run=dry_run)
    assert error.value.code == "COLLISION"
    assert not root.exists()


def test_files_sharing_a_directory_are_valid_in_dry_run(monkeypatch, tmp_path):
    client = Gofile()
    files = [
        {"id": "a", "name": "first", "size": 0, "_parts": ["nested"]},
        {"id": "b", "name": "second", "size": 0, "_parts": ["nested"]},
    ]
    monkeypatch.setattr(client, "walk", lambda *args, **kwargs: files)
    result = client.download("root", tmp_path / "output", dry_run=True)
    assert len(result) == 2 and all(item["planned"] for item in result)
