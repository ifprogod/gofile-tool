"""Persistent job transitions, tampering, cancellation, interrupted recovery and locking."""

import json
import os
import subprocess
import sys
import threading
from unittest.mock import Mock

import pytest

from gofile_tool import GofileError
from gofile_tool.jobs import download_queue as q
from gofile_tool.jobs.journal import Journal
from tests.support.http import Response, network


def setup_job(tmp_path):
    queue = q.DownloadQueue(tmp_path / "queue")
    job = queue.add("valid", str(tmp_path / "out"))
    client = Mock(token="SYNTHETIC_SECRET", cancel_event=None)
    client.download.return_value = [{"ok": True}]
    return queue, job["id"], client


def test_roundtrip_done_idempotent_resume(tmp_path):
    queue, identifier, client = setup_job(tmp_path)
    assert len(queue.list()) == 1
    assert queue.status(identifier)["status"] == "queued"
    result = queue.run(identifier, client, password="EPHEMERAL_SECRET")
    assert result["status"] == "done" and result["attempts"] == 1
    assert "SECRET" not in json.dumps(queue.status(identifier))
    assert queue.run(identifier, client)["attempts"] == 1
    assert client.download.call_count == 1
    assert queue.cancel(identifier)["status"] == "done"
    assert queue.run(identifier, client, resume=True)["attempts"] == 2
    assert client.cancel_event is None


def test_no_queue_listing_does_not_create(tmp_path):
    directory = tmp_path / "missing"
    assert q.DownloadQueue(directory).list() == []
    assert not directory.exists()


@pytest.mark.parametrize("token", [None, "", 123])
def test_no_implicit_guest(tmp_path, token):
    queue, identifier, client = setup_job(tmp_path)
    client.token = token
    with pytest.raises(GofileError, match="explicit account token"):
        queue.run(identifier, client)
    client.download.assert_not_called()
    assert queue.status(identifier)["attempts"] == 0


def test_cancel_before_start_and_explicit_resume(tmp_path):
    queue, identifier, client = setup_job(tmp_path)
    assert queue.cancel(identifier)["status"] == "cancel_requested"
    queue.cancel(identifier)
    assert queue.run(identifier, client)["status"] == "cancelled"
    client.download.assert_not_called()
    with pytest.raises(GofileError, match="explicit resume"):
        queue.run(identifier, client)
    assert queue.run(identifier, client, resume=True)["status"] == "done"


def test_cancel_running_snapshot_and_lock(tmp_path):
    queue, identifier, client = setup_job(tmp_path)

    def download(*args, **kwargs):
        assert queue.status(identifier)["status"] == "running"
        assert queue.list()[0]["status"] == "running"
        with pytest.raises(GofileError) as error:
            queue.run(identifier, Mock(token=client.token, cancel_event=None), resume=True)
        assert error.value.code == "BUSY"
        queue.cancel(identifier)
        assert client.cancel_event.is_set()
        return [{"ok": False}]

    client.download.side_effect = download
    assert queue.run(identifier, client)["status"] == "cancelled"
    assert client.cancel_event is None


def test_existing_cancel_event_preserved(tmp_path):
    queue, identifier, client = setup_job(tmp_path)
    event = threading.Event()
    event.set()
    client.cancel_event = event
    assert queue.run(identifier, client)["status"] == "cancelled"
    event.clear()
    assert queue.run(identifier, client, resume=True)["status"] == "done"
    assert client.cancel_event is event


def test_partial_failure_and_account_binding(tmp_path):
    queue, identifier, client = setup_job(tmp_path)
    client.download.return_value = [{"ok": True}, {"ok": False}]
    assert queue.run(identifier, client)["status"] == "failed"
    client.token = "OTHER"
    with pytest.raises(GofileError, match="different account"):
        queue.run(identifier, client, resume=True)


@pytest.mark.parametrize(
    "failure",
    [KeyboardInterrupt(), OSError("disk full"), GofileError("NETWORK_ERROR", "private URL SECRET")],
)
def test_interrupted_job_restores_client_and_needs_resume(tmp_path, failure):
    queue, identifier, client = setup_job(tmp_path)
    client.download.side_effect = failure
    with pytest.raises(type(failure)):
        queue.run(identifier, client)
    assert client.cancel_event is None
    assert queue.status(identifier)["status"] == "interrupted"
    assert "SECRET" not in (queue.root / identifier / "state.part.json").read_text()
    with pytest.raises(GofileError, match="explicit resume"):
        queue.run(identifier, client)
    client.download.side_effect = None
    assert queue.run(identifier, client, resume=True)["status"] == "done"


@pytest.mark.parametrize(
    "edit",
    [
        {"version": True},
        {"version": 2},
        {"kind": "upload"},
        {"id": "other"},
        {"status": "alien"},
        {"status": []},
        {"attempts": False},
        {"attempts": -1},
        {"out": 1},
        {"out": "relative"},
        {"workers": True},
        {"workers": 0},
        {"verify": 1},
        {"selection": []},
        {"selection": {"secret": "SECRET"}},
        {"selection": {"include": 5}},
        {"selection": {"max_files": True}},
        {"account_binding": 4},
        {"code": "https://gofile.io/d/valid"},
        {"code": "../escape"},
    ],
)
def test_tampered_state_never_downloads(tmp_path, edit):
    queue, identifier, client = setup_job(tmp_path)
    with Journal(queue.root / identifier) as journal:
        state = journal.read()
        state.update(edit)
        journal.write(state)
    before = (queue.root / identifier / "state.part.json").read_bytes()
    for action in [lambda: queue.status(identifier), lambda: queue.run(identifier, client)]:
        with pytest.raises(GofileError):
            action()
    client.download.assert_not_called()
    assert (queue.root / identifier / "state.part.json").read_bytes() == before


@pytest.mark.parametrize("identifier", [None, "../x", "", "A" * 32, 7])
def test_bad_ids(tmp_path, identifier):
    with pytest.raises(GofileError):
        q.DownloadQueue(tmp_path).status(identifier)


def test_missing_and_corrupt_snapshots(tmp_path, monkeypatch):
    queue, identifier, _ = setup_job(tmp_path)
    path = queue.root / identifier / "state.part.json"
    for data in [b"{", b"[]", b"null", b"{" * 2000]:
        path.write_bytes(data)
        with pytest.raises(GofileError):
            queue.status(identifier)
    monkeypatch.setattr(q.queue, "MAX_JOURNAL", 2)
    with pytest.raises(GofileError):
        queue.status(identifier)
    path.unlink()
    with pytest.raises(GofileError):
        queue.status(identifier)
    with pytest.raises(GofileError):
        q._validate(None, identifier)
    with pytest.raises(GofileError):
        queue.status("0" * 32)


@pytest.mark.parametrize(
    "options", [{"workers": True}, {"workers": 1025}, {"verify": 1}, {"include": []}]
)
def test_add_invalid_options(tmp_path, options):
    with pytest.raises(GofileError):
        q.DownloadQueue(tmp_path / "absent").add("valid", ".", **options)
    assert not (tmp_path / "absent").exists()


def test_queue_bounds(tmp_path, monkeypatch):
    queue, _, _ = setup_job(tmp_path)
    monkeypatch.setattr(os, "listdir", lambda *a: [f"{i:032x}" for i in range(1_000_000)])
    with pytest.raises(GofileError, match="limited"):
        queue.add("valid", ".")
    monkeypatch.setattr(os, "listdir", lambda *a: [f"{i:032x}" for i in range(1_000_001)])
    with pytest.raises(GofileError, match="exceeds"):
        queue.list()


def test_symlink_queue_rejected(tmp_path):
    if os.name != "posix":
        return
    queue, identifier, client = setup_job(tmp_path)
    external = tmp_path / "external"
    external.mkdir()
    link_id = "0" * 32
    (queue.root / link_id).symlink_to(external, target_is_directory=True)
    with pytest.raises((GofileError, OSError)):
        queue.run(link_id, client)
    assert list(external.iterdir()) == []


def test_cli_local_commands_and_runtime_auth(tmp_path, capsys, monkeypatch):
    directory = str(tmp_path / "queue")
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    assert q.main(["add", "valid", "--queue-dir", directory]) == 0
    identifier = json.loads(capsys.readouterr().out)["data"]["result"]["id"]
    for action in ["list", "status", "cancel"]:
        assert (
            q.main([action, *([] if action == "list" else [identifier]), "--queue-dir", directory])
            == 0
        )
        assert json.loads(capsys.readouterr().out)["ok"]
    assert q.main(["run", identifier, "--queue-dir", directory]) != 0
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "AUTH_REQUIRED"
    assert q.main(["list", "--resume", "--queue-dir", directory]) == 2
    capsys.readouterr()
    monkeypatch.setattr(q.DownloadQueue, "list", Mock(side_effect=OSError("SECRET")))
    # FILESYSTEM_ERROR keeps the shared exit code (6); the cause stays out of the envelope.
    assert q.main(["list", "--queue-dir", directory]) == 6
    assert "SECRET" not in capsys.readouterr().out


def test_portable_queue_adapter(tmp_path, monkeypatch):
    from gofile_tool.filesystem import store

    monkeypatch.setattr(store.locks, "ANCHORED", False)
    monkeypatch.setattr(store.store, "ANCHORED", False)
    queue, identifier, client = setup_job(tmp_path)
    assert len(queue.list()) == 1
    assert queue.run(identifier, client)["status"] == "done"


def test_cli_run_token_file_and_partial_failure(tmp_path, monkeypatch, capsys):
    import gofile_tool

    queue, identifier, client = setup_job(tmp_path)
    monkeypatch.setattr(gofile_tool, "Gofile", Mock(return_value=client))
    token = tmp_path / "credential"
    token.write_text(client.token)
    token.chmod(0o600)
    command = ["run", identifier, "--queue-dir", str(queue.root), "--token-file", str(token)]
    assert q.main(command) == 0
    assert json.loads(capsys.readouterr().out)["data"]["result"]["status"] == "done"
    client.download.return_value = [{"ok": False}]
    assert q.main([*command, "--resume"]) != 0
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "PARTIAL_FAILURE"


def test_queue_module_entrypoint(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "gofile_tool.jobs.download_queue",
            "list",
            "--queue-dir",
            str(tmp_path / "absent"),
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0 and json.loads(result.stdout)["data"]["result"] == []


def test_real_process_death_releases_lock_and_verified_resume(tmp_path, monkeypatch, g, metadata):
    queue = q.DownloadQueue(tmp_path / "queue")
    output = tmp_path / "out"
    job = queue.add("valid", str(output))
    script = """
import json,os
from pathlib import Path
from gofile_tool.jobs.download_queue import DownloadQueue
class Client:
    token = TOKEN
    cancel_event = None
    def download(self, code, outdir, **kwargs):
        root=Path(outdir);root.mkdir(mode=0o700)
        (root/'test.bin.part').write_bytes(b'a')
        (root/'test.bin.part.json').write_text(json.dumps(IDENTITY))
        os._exit(23)
DownloadQueue(DIRECTORY).run(IDENTIFIER, Client())
"""
    script = (
        script.replace("TOKEN", repr(g.token))
        .replace("IDENTITY", repr({k: metadata[k] for k in ("id", "size", "md5")}))
        .replace("DIRECTORY", repr(str(queue.root)))
        .replace("IDENTIFIER", repr(job["id"]))
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=15
    )
    assert result.returncode == 23, result.stderr
    assert queue.status(job["id"])["status"] == "running"
    with pytest.raises(GofileError, match="explicit resume"):
        queue.run(job["id"], g)
    monkeypatch.setattr(g, "walk", Mock(return_value=[metadata]))
    session = network(monkeypatch, g, [Response(b"bc", 206, {"Content-Range": "bytes 1-2/3"})])
    assert queue.run(job["id"], g, resume=True)["status"] == "done"
    assert (output / "test.bin").read_bytes() == b"abc"
    assert session.get.call_args.kwargs["headers"]["Range"] == "bytes=1-"
    g.walk.assert_called_once()


def test_queue_missing_job_id_names_the_action(tmp_path, capsys):
    """run/status/cancel without an id must ask for JOB_ID, not complain about its format."""
    from gofile_tool.jobs.download_queue import cli as queue_cli

    for action in ("run", "status", "cancel"):
        assert queue_cli.main([action, "--queue-dir", str(tmp_path)]) == 2
        envelope = json.loads(capsys.readouterr().out)
        assert envelope["error"]["code"] == "INVALID_INPUT"
        assert f"queue {action}: JOB_ID required" in envelope["error"]["message"]
