"""`--stream-json` progress events: JSON Lines during run, envelope stays last."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from gofile_tool import Gofile
from gofile_tool.cli.output import output_mode
from gofile_tool.cli.stream_events import emit_event


def test_emit_event_is_noop_without_flag(capsys):
    from argparse import Namespace

    emit_event(Namespace(stream_json=False), {"event": "upload_start"})
    emit_event(None, {"event": "upload_start"})
    assert capsys.readouterr().out == ""


def test_emit_event_prints_versioned_json_line(capsys):
    from argparse import Namespace

    emit_event(Namespace(stream_json=True), {"event": "file_done", "file": "a.txt", "ok": True})
    line = json.loads(capsys.readouterr().out)
    assert line["schema_version"] == "1"
    assert line["event"] == "file_done"
    assert line["file"] == "a.txt"


def test_output_mode_forces_json_for_stream_json():
    from argparse import Namespace

    args = Namespace(json=False, format="rich", stream_json=True)
    assert output_mode(args) == "json"
    assert output_mode(argv=["upload", "x", "--stream-json"]) == "json"


@pytest.fixture()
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
    return client, root, directory


def _run_engine(args, monkeypatch, client):
    from gofile_tool.cli import engine

    monkeypatch.setattr(engine.runner, "Gofile", lambda **kw: client)
    return engine.run(args)


def test_recursive_upload_emits_events_sequential(job, monkeypatch, capsys):
    client, root, directory = job
    envelope, code, _ = _run_engine(
        [
            "up",
            str(root),
            "--recursive",
            "--folder-id",
            "dest",
            "--job-dir",
            str(directory),
            "--stream-json",
        ],
        monkeypatch,
        client,
    )
    assert code == 0 and envelope["ok"]
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [e["event"] for e in events] == ["upload_start", "file_done", "upload_done"]
    assert events[0]["total_files"] == 1
    done = [e for e in events if e["event"] == "file_done"]
    assert all(e["ok"] and e["skipped"] is False for e in done)
    assert done[0]["file"] == "nested/file"
    assert events[-1] == {
        "schema_version": "1",
        "event": "upload_done",
        "uploaded": 1,
        "skipped": 0,
        "failed": 0,
    }


def test_recursive_upload_emits_events_parallel(job, monkeypatch, capsys):
    client, root, directory = job
    envelope, code, _ = _run_engine(
        [
            "up",
            str(root),
            "--recursive",
            "--folder-id",
            "dest",
            "--job-dir",
            str(directory),
            "--upload-workers",
            "2",
            "--stream-json",
        ],
        monkeypatch,
        client,
    )
    assert code == 0 and envelope["ok"]
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    names = [e["event"] for e in events]
    assert names[0] == "upload_start" and names[-1] == "upload_done"
    assert names.count("file_done") == 1


@pytest.mark.parametrize("workers", ["1", "2"])
def test_resume_run_reports_skipped_files(job, monkeypatch, capsys, workers):
    client, root, directory = job
    args = [
        "up",
        str(root),
        "--recursive",
        "--folder-id",
        "dest",
        "--job-dir",
        str(directory),
        "--upload-workers",
        workers,
        "--stream-json",
    ]
    _run_engine(args, monkeypatch, client)
    capsys.readouterr()  # drop first run output
    envelope, code, _ = _run_engine(args + ["--resume"], monkeypatch, client)
    assert code == 0 and envelope["ok"]
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    done = [e for e in events if e["event"] == "file_done"]
    assert done and all(e["skipped"] for e in done)
    assert events[-1]["skipped"] == 1


def test_single_file_upload_emits_start_and_done(tmp_path, monkeypatch, capsys, fake_service):
    local = tmp_path / "one.txt"
    local.write_text("single file payload")
    key = tmp_path / "guest.key"
    from gofile_tool.cli import engine

    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0 and created["ok"]
    envelope, code, _ = engine.run(
        ["upload", str(local), "--token-file", str(key), "--auth-mode", "api", "--stream-json"]
    )
    assert code == 0 and envelope["ok"]
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    # the guest creation line is not an event; only upload events remain
    assert [e["event"] for e in events] == ["upload_start", "file_done"]
    assert events[0]["total_files"] == 1
    assert events[1]["file"] == str(local)
    assert events[1]["ok"] is True


def test_recursive_upload_runs_verify_sample(job, monkeypatch, capsys):
    """The recursive path feeds `data.files` entries (no single-file fallback)."""
    from gofile_tool.cli import engine

    client, root, directory = job

    def fake_download(code, outdir, **kwargs):
        target = Path(outdir) / "nested-file.bin"
        target.write_bytes((root / "nested" / "file").read_bytes())
        return [{"file": target.name, "path": str(target), "ok": True}]

    client.download = fake_download  # type: ignore[method-assign]
    monkeypatch.setattr(engine.runner, "Gofile", lambda **kw: client)
    envelope, code, _ = engine.run(
        [
            "up",
            str(root),
            "--recursive",
            "--folder-id",
            "dest",
            "--job-dir",
            str(directory),
            "--verify-sample",
            "100",
            "--json",
        ]
    )
    assert code == 0 and envelope["ok"]
    report = envelope["data"]["verify_sample"]
    assert report["sampled"] == 1 and report["ok"] == 1 and report["mismatch"] == []


def test_stream_json_missing_target_still_emits_start(tmp_path, monkeypatch, capsys, fake_service):
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0
    missing = tmp_path / "no-such-file.bin"
    envelope, code, _ = engine.run(
        ["upload", str(missing), "--token-file", str(key), "--auth-mode", "api", "--stream-json"]
    )
    assert code != 0
    events = [
        json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")
    ]
    start = [e for e in events if e.get("event") == "upload_start"]
    assert start and start[0]["total_bytes"] is None


def test_stream_json_stat_failure_is_survivable(tmp_path, monkeypatch, capsys, fake_service):
    from gofile_tool.cli import commands as commands_mod
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0
    local = tmp_path / "stat-fail.bin"
    local.write_bytes(b"content that uploads anyway")

    class ExplodingPath(type(Path(local))):
        """commands.Path that pretends the target is a file whose stat always fails."""

        def is_file(self, *args, **kwargs):  # noqa: ARG002 - force the stat branch
            return True

        def stat(self, *args, **kwargs):  # noqa: ARG002
            raise OSError("simulated stat failure")

    monkeypatch.setattr(commands_mod, "Path", ExplodingPath)
    envelope, code, _ = engine.run(
        ["upload", str(local), "--token-file", str(key), "--auth-mode", "api", "--stream-json"]
    )
    # the upload itself does not depend on commands.Path, so the run still succeeds
    assert code == 0 and envelope["ok"]
    events = [
        json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")
    ]
    start = [e for e in events if e.get("event") == "upload_start"]
    assert start and start[0]["total_bytes"] is None


# --- long-command progress (issue #155) -----------------------------------


def _streaming_args(flag: bool = True):
    from argparse import Namespace

    return Namespace(stream_json=flag)


def test_streamed_gates_on_the_command_list():
    from gofile_tool.cli import stream_events

    assert stream_events.streamed(_streaming_args(), "sync") is True
    assert stream_events.streamed(_streaming_args(False), "sync") is False
    assert stream_events.streamed(None, "sync") is False
    assert stream_events.streamed(_streaming_args(), "info") is False
    assert stream_events.streamed(_streaming_args(), None) is False


def test_command_events_emit_start_and_matching_done(capsys):
    from gofile_tool.cli.stream_events import command_events

    with command_events(_streaming_args(), "sync"):
        pass
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [e["event"] for e in events] == ["command_start", "command_done"]
    assert events[1] == {
        "schema_version": "1",
        "event": "command_done",
        "command": "sync",
        "ok": True,
        "elapsed_ms": events[1]["elapsed_ms"],
    }
    assert isinstance(events[1]["elapsed_ms"], int)


def test_command_events_report_failure_then_propagate(capsys):
    from gofile_tool.cli.stream_events import command_events

    with pytest.raises(RuntimeError):
        with command_events(_streaming_args(), "pack-upload"):
            raise RuntimeError("boom")
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [e["event"] for e in events] == ["command_start", "command_done"]
    assert events[1]["ok"] is False


def test_command_events_are_silent_without_the_flag(capsys):
    from gofile_tool.cli.stream_events import command_events

    with command_events(_streaming_args(False), "sync"):
        pass
    with command_events(_streaming_args(), "info"):
        pass
    assert capsys.readouterr().out == ""


def test_emit_item_events_streams_the_first_per_item_list(capsys):
    from gofile_tool.cli.stream_events import emit_item_events

    result = {
        "pushed": [{"path": "a.bin", "ok": True, "size": 3}, {"path": "b.bin", "skipped": True}],
        "files": [{"path": "ignored.bin"}],
        "count": 2,
    }
    emit_item_events(_streaming_args(), "sync", result)
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [e["event"] for e in events] == ["item_done", "item_done"]
    assert events[0] == {
        "schema_version": "1",
        "event": "item_done",
        "command": "sync",
        "kind": "pushed",
        "path": "a.bin",
        "ok": True,
        "size": 3,
    }
    assert events[1]["skipped"] is True


@pytest.mark.parametrize(
    "result",
    [None, {}, {"pushed": []}, {"pushed": ["not-a-mapping"]}, {"pushed": None}, {"count": 1}],
)
def test_emit_item_events_ignores_results_without_rows(result, capsys):
    from gofile_tool.cli.stream_events import emit_item_events

    emit_item_events(_streaming_args(), "sync", result)
    assert capsys.readouterr().out == ""


def test_emit_item_events_is_silent_without_the_flag(capsys):
    from gofile_tool.cli.stream_events import emit_item_events

    emit_item_events(_streaming_args(False), "sync", {"pushed": [{"path": "a"}]})
    emit_item_events(_streaming_args(), "info", {"pushed": [{"path": "a"}]})
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("command", ["sync", "pack-upload", "dedup", "batch", "verify"])
def test_long_commands_accept_stream_json_in_help_and_option_policy(command):

    from gofile_tool.cli.command_help.api import command_help_text
    from gofile_tool.cli.option_policy import reject_unused_options
    from gofile_tool.cli.parser import build_parser

    text = command_help_text(command)
    assert "[--stream-json]" in text
    assert "--stream-json" in text
    reject_unused_options(build_parser(), ["--stream-json"], command)
    reject_unused_options(build_parser(), [], command)


def test_short_commands_still_reject_stream_json():
    from gofile_tool.cli.option_policy import reject_unused_options
    from gofile_tool.cli.parser import build_parser
    from gofile_tool.errors import GofileError

    with pytest.raises(GofileError) as error:
        reject_unused_options(build_parser(), ["--stream-json"], "info")
    assert error.value.code == "INVALID_INPUT"
    assert "--stream-json" in error.value.as_dict()["message"]


def test_long_command_emits_start_done_and_item_events(capsys):
    """A wrapped long command produces start, per-item, then done in that order."""
    from gofile_tool.cli.stream_events import command_events, emit_item_events

    args = _streaming_args()
    with command_events(args, "dedup"):
        result = {"groups": [{"path": "x", "size": 1}, {"path": "y", "size": 2}]}
        emit_item_events(args, "dedup", result)
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [e["event"] for e in events] == [
        "command_start",
        "item_done",
        "item_done",
        "command_done",
    ]
    assert events[1]["kind"] == "groups" and events[1]["path"] == "x"
    assert events[-1]["ok"] is True
