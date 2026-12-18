"""Durable upload state transitions, verified reuse and uncertain-commit refusal."""

import contextlib
import hashlib
import json
from unittest.mock import Mock

import pytest

from gofile_tool import Gofile, GofileError
from gofile_tool.cli.engine import run
from gofile_tool.jobs import journal as module
from gofile_tool.jobs.journal import Journal, job_status


@pytest.fixture
def job(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "nested").mkdir()
    (root / "nested/file").write_bytes(b"abc")
    directory = tmp_path / "job"
    client = Gofile(token="owner", auth_mode="api")
    remote = {}
    client.info = Mock(
        side_effect=lambda code, **kw: {
            "data": {"type": "folder", "id": "dest"} if code == "dest" else remote[code]
        }
    )
    client.request = Mock(return_value={"data": {"id": "folder1"}})

    def upload(path, **kw):
        data = path.read_bytes()
        result = {
            "ok": True,
            "file_id": "file1",
            "size": len(data),
            "md5": hashlib.md5(data).hexdigest(),
            "sha256": hashlib.sha256(data).hexdigest(),
            "verified_remote": True,
        }
        remote["file1"] = {
            "id": "file1",
            "type": "file",
            "size": result["size"],
            "md5": result["md5"],
            "canAccess": True,
        }
        return result

    client.upload = Mock(side_effect=upload)
    return client, root, directory, remote


def change(directory, edit):
    with Journal(directory) as journal:
        state = journal.read()
        edit(state)
        journal.write(state)


def test_upload_and_verified_resume(job):
    client, root, directory, remote = job
    result = client.upload_tree(root, "dest", directory)
    assert result["failed"] == 0 and result["completed"] == 1
    assert client.request.call_args.args[:2] == ("POST", "/contents/createFolder")
    again = client.upload_tree(root, "dest", directory, resume=True)
    assert again["files"][0]["skipped"]
    assert client.upload.call_count == client.request.call_count == 1
    state = job_status(directory)
    assert "owner" not in json.dumps(state) and state["inflight"] is None
    with pytest.raises(GofileError, match="already exists"):
        client.upload_tree(root, "dest", directory)
    remote["file1"]["md5"] = "0" * 32
    failed = client.upload_tree(root, "dest", directory, resume=True)
    assert failed["failed"] and client.upload.call_count == 1


def test_unknown_commit_not_replayed(job):
    client, root, directory, _ = job
    client.upload.side_effect = GofileError("NETWORK_ERROR", "ambiguous")
    assert client.upload_tree(root, "dest", directory)["inflight"]["kind"] == "upload"
    with pytest.raises(GofileError, match="reconciliation"):
        client.upload_tree(root, "dest", directory, resume=True)
    assert client.upload.call_count == 1


@pytest.mark.parametrize(
    "change_state",
    [
        lambda s: s.update(directories=[]),
        lambda s: s.update(files=[]),
        lambda s: s["files"].update(
            {
                "nested/file": {
                    "state": "alien",
                    "sha256": hashlib.sha256(b"abc").hexdigest(),
                    "md5": hashlib.md5(b"abc").hexdigest(),
                    "size": 3,
                }
            }
        ),
        lambda s: s["files"].update({"nested/file": {}}),
    ],
)
def test_invalid_resume_ledger(job, change_state):
    client, root, directory, _ = job
    client.upload_tree(root, "dest", directory)
    change(directory, change_state)
    try:
        result = client.upload_tree(root, "dest", directory, resume=True)
    except GofileError as error:
        assert error.code == "INVALID_INPUT"
    else:
        assert result["failed"] and result["error"]["code"] == "INVALID_INPUT"


def test_changed_source_and_missing_job(job):
    client, root, directory, _ = job
    with pytest.raises(GofileError):
        client.upload_tree(root, "dest", directory, resume=True)
    client.upload_tree(root, "dest", directory)
    (root / "nested/file").write_text("changed")
    with pytest.raises(GofileError, match="changed"):
        client.upload_tree(root, "dest", directory, resume=True)


def test_bad_inputs_and_bounds(job, monkeypatch):
    client, root, directory, _ = job
    for src, dst in [(root, None), (root, root / "job"), (root / "missing", directory)]:
        with pytest.raises(GofileError):
            client.upload_tree(src, "dest", dst)
    from gofile_tool.transfers import upload_tree

    original = upload_tree.prepare.plan_upload

    def excessive(*args, **kwargs):
        plan = original(*args, **kwargs)
        plan["total"] = 10_000_001
        return plan

    monkeypatch.setattr(upload_tree.prepare, "plan_upload", excessive)
    with pytest.raises(GofileError, match="10000000"):
        client.upload_tree(root, "dest", directory)
    client.request.assert_not_called()


@pytest.mark.parametrize("kind", ["root", "folder", "unverified", "filesystem"])
def test_partial_failures(job, kind):
    client, root, directory, _ = job
    if kind == "root":
        client.info.side_effect = None
        client.info.return_value = {"data": {"type": "file"}}
    elif kind == "folder":
        client.request.return_value = {"data": []}
    elif kind == "unverified":
        client.upload.side_effect = None
        client.upload.return_value = {"ok": True, "verified_remote": False}
    else:
        client.upload.side_effect = OSError("disk")
    result = client.upload_tree(root, "dest", directory)
    assert result["failed"] == 1


def test_journal_corruption_and_size(tmp_path, monkeypatch):
    with pytest.raises(GofileError):
        job_status(None)
    with pytest.raises(GofileError):
        job_status(tmp_path)
    with Journal(tmp_path) as journal:
        assert journal.read() is None
        journal.write({"version": 1})
        monkeypatch.setattr(module.api, "MAX_JOURNAL", 1)
        monkeypatch.setattr(module.json, "MAX_JOURNAL", 1)
        with pytest.raises(GofileError):
            journal.read()
        with pytest.raises(GofileError):
            journal.write({"version": 1})
        monkeypatch.setattr(module.api, "MAX_JOURNAL", 1024)
        monkeypatch.setattr(module.json, "MAX_JOURNAL", 1024)
        with journal.store.open(".part.json", "wb") as stream:
            stream.write(b"{")
        with pytest.raises(GofileError, match="corrupt"):
            journal.read()
        journal.write({"version": 2})
        with pytest.raises(GofileError):
            journal.read()


def test_cli_upload_job(job, monkeypatch):
    client, root, directory, _ = job
    from gofile_tool.cli import engine

    monkeypatch.setattr(engine.runner, "Gofile", lambda **kw: client)
    args = ["up", str(root), "--recursive", "--folder-id", "dest", "--job-dir", str(directory)]
    output, code, _ = run(args)
    assert code == 0 and output["data"]["completed"] == 1
    assert run(["job-status", "--job-dir", str(directory)])[1] == 0
    assert run(args + ["--public"])[1] == 2
    change(directory, lambda s: s["files"]["nested/file"].update(state="invalid"))
    output, code, _ = run(args + ["--resume"])
    assert code == 5 and output["data"]["failed"]


def test_new_job_rejects_an_existing_journal_without_decoding_it(job):
    import sqlite3

    client, root, directory, _ = job
    # A journal whose rows cannot be decoded is still a journal: a new job must not read it.
    with Journal(directory) as journal:
        with journal.store.open(".part.json", "wb") as stream:
            stream.write(b"{")
    with pytest.raises(GofileError, match="already exists") as json_collision:
        client.upload_tree(root, "dest", directory)
    assert json_collision.value.code == "COLLISION"

    other = directory.parent / "job-sqlite"
    client.upload_tree(root, "dest", other, journal_backend="sqlite")
    with contextlib.closing(sqlite3.connect(other / "state.sqlite3")) as conn:
        conn.execute("DROP TABLE files")
        conn.commit()
    with pytest.raises(GofileError, match="already exists") as sqlite_collision:
        client.upload_tree(root, "dest", other, journal_backend="sqlite")
    assert sqlite_collision.value.code == "COLLISION"


def test_binding_is_the_canonical_json_digest(job):
    from gofile_tool.filesystem.paths import normalize_code
    from gofile_tool.transfers.upload_plan import plan_upload
    from gofile_tool.transfers.upload_tree.prepare import prepare_job

    client, root, directory, _ = job
    # More files than the piecewise hasher streams, so the walked containers are exercised.
    for index in range(70):
        (root / f"extra-{index:03d}").write_bytes(b"x" * index)
    prepared = prepare_job(client, root, "dest", directory / "binding", workers=1)
    expected = hashlib.sha256(
        json.dumps(
            {
                "source": str(root.absolute()),
                "destination": normalize_code("dest"),
                "plan": plan_upload(root, recursive=True),
                "account": hashlib.sha256(b"owner").hexdigest(),
                "hashes": prepared.prepared,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    assert prepared.binding == expected


def test_journal_lock(job):
    _, _, directory, _ = job
    with Journal(directory):
        with pytest.raises(GofileError, match="Another process"):
            with Journal(directory):
                pass


@pytest.mark.parametrize(
    "content,remote_size", [(b"", False), (b"a", True), (b"", 0.0), (b"a", 1.0)]
)
def test_resume_does_not_treat_noninteger_size_as_integer(job, content, remote_size):
    client, root, directory, remote = job
    (root / "nested/file").write_bytes(content)
    assert client.upload_tree(root, "dest", directory)["failed"] == 0
    remote["file1"]["size"] = remote_size
    result = client.upload_tree(root, "dest", directory, resume=True)
    assert result["failed"] == 1 and result["error"]["code"] == "INTEGRITY_ERROR"
    assert client.upload.call_count == client.request.call_count == 1
