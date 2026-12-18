"""Corrupt resume ledgers must not trigger remote writes or rewrite the journal."""

import hashlib
from unittest.mock import Mock

import pytest

from gofile_tool import Gofile, GofileError
from gofile_tool.jobs.journal import Journal


def completed_job(tmp_path, parent="nested"):
    root = tmp_path / "source"
    (root / parent).mkdir(parents=True)
    (root / parent / "file").write_bytes(b"a")
    directory = tmp_path / "job"
    client = Gofile(token="synthetic-owner", auth_mode="api")
    remote = {"id": "file1", "type": "file", "size": 1, "md5": hashlib.md5(b"a").hexdigest()}
    client.info = Mock(
        side_effect=lambda code, **kw: {"data": {"type": "folder"} if code == "dest" else remote}
    )
    client.request = Mock(return_value={"data": {"id": "folder1"}})
    client.upload = Mock(
        return_value={
            "ok": True,
            "file_id": "file1",
            "verified_remote": True,
            "sha256": hashlib.sha256(b"a").hexdigest(),
        }
    )
    assert client.upload_tree(root, "dest", directory)["failed"] == 0
    client.info.reset_mock()
    client.request.reset_mock()
    client.upload.reset_mock()
    return client, root, directory, remote


def edit_ledger(directory, edit):
    with Journal(directory) as journal:
        state = journal.read()
        edit(state)
        journal.write(state)
    return (directory / "state.part.json").read_bytes()


def resume_error(client, root, directory):
    try:
        result = client.upload_tree(root, "dest", directory, resume=True)
    except GofileError as error:
        return error.code
    assert result["failed"] == 1, "Corrupt resume unexpectedly succeeded"
    return result["error"]["code"]


@pytest.mark.parametrize(
    "edit_record",
    [
        lambda state: state["files"].update({"nested/file": []}),
        lambda state: state["files"].update({"nested/file": {}}),
        lambda state: state["files"]["nested/file"].update(state="alien"),
        lambda state: state["files"]["nested/file"].update(sha256="wrong"),
        lambda state: state["files"]["nested/file"].update(md5="wrong"),
        lambda state: state["files"]["nested/file"].update(size=True),
        lambda state: state["files"]["nested/file"].update(size=1.0),
        lambda state: state["files"]["nested/file"].update(id="../escape"),
        lambda state: state["files"]["nested/file"].pop("id"),
        lambda state: state["files"]["nested/file"].update(id=7),
    ],
)
def test_all_file_history_is_checked_before_recreating_directories(tmp_path, edit_record):
    client, root, directory, _ = completed_job(tmp_path)

    def corrupt(state):
        state["directories"].pop("nested")
        edit_record(state)

    before = edit_ledger(directory, corrupt)
    assert resume_error(client, root, directory) == "INVALID_INPUT"
    client.info.assert_not_called()
    client.request.assert_not_called()
    client.upload.assert_not_called()
    assert (directory / "state.part.json").read_bytes() == before


@pytest.mark.parametrize("identifier", [None, True, 5, [], "../outside", ""])
def test_invalid_directory_ids_fail_without_writes(tmp_path, identifier):
    client, root, directory, _ = completed_job(tmp_path)

    def corrupt(state):
        state["directories"]["nested"] = identifier
        state["files"]["nested/file"]["state"] = "pending"

    before = edit_ledger(directory, corrupt)
    assert resume_error(client, root, directory) == "INVALID_INPUT"
    client.info.assert_not_called()
    client.request.assert_not_called()
    client.upload.assert_not_called()
    assert (directory / "state.part.json").read_bytes() == before


def test_missing_inflight_marker_never_replays_a_pending_upload(tmp_path):
    client, root, directory, _ = completed_job(tmp_path)

    def corrupt(state):
        state.pop("inflight")
        state["files"]["nested/file"]["state"] = "pending"

    before = edit_ledger(directory, corrupt)
    assert resume_error(client, root, directory) == "PARTIAL_FAILURE"
    client.request.assert_not_called()
    client.upload.assert_not_called()
    assert (directory / "state.part.json").read_bytes() == before


def test_orphan_directory_ledger_is_rejected_before_repair_writes(tmp_path):
    client, root, directory, _ = completed_job(tmp_path, "nested/inner")
    before = edit_ledger(directory, lambda state: state["directories"].pop("nested"))
    assert resume_error(client, root, directory) == "INVALID_INPUT"
    client.info.assert_not_called()
    client.request.assert_not_called()
    client.upload.assert_not_called()
    assert (directory / "state.part.json").read_bytes() == before


def test_completed_remote_files_verify_before_any_new_directory(tmp_path):
    client, root, directory, remote = completed_job(tmp_path)
    before = edit_ledger(directory, lambda state: state["directories"].pop("nested"))
    remote["md5"] = "changed"
    assert resume_error(client, root, directory) == "INTEGRITY_ERROR"
    client.request.assert_not_called()
    client.upload.assert_not_called()
    assert (directory / "state.part.json").read_bytes() == before
