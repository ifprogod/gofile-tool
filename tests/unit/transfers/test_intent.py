"""Upload idempotency intents: keyed replay of completed results, fail-closed corruption."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from unittest.mock import Mock

import pytest

from gofile_tool import Gofile
from gofile_tool.errors import GofileError
from gofile_tool.transfers import intent


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    return tmp_path / "state"


def _job_fixture(tmp_path: Path):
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
        import hashlib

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


def test_resolve_key_off_custom_and_auto():
    assert intent.resolve_key(None, "h", "d") is None
    assert intent.resolve_key("agent-1", "h", "d") == "agent-1"
    first = intent.resolve_key("auto", "h", "d", now=1000.0)
    again = intent.resolve_key("auto", "h", "d", now=1100.0)
    later = intent.resolve_key("auto", "h", "d", now=7000.0)
    other_dest = intent.resolve_key("auto", "h", "other", now=1000.0)
    assert first == again  # same 10-minute bucket
    assert first != later  # next bucket
    assert first != other_dest  # destination participates


def test_save_and_load_roundtrip_and_permissions():
    intent.mark_inflight("k1", kind="single", plan_hash="h", dest="")
    record = intent.load("k1")
    assert record["state"] == "inflight" and record["kind"] == "single"
    intent.mark_done("k1", {"file_id": "f1", "ok": True}, kind="single")
    record = intent.load("k1")
    assert record["state"] == "done"
    assert record["result"] == {"file_id": "f1", "ok": True}
    mode = stat.S_IMODE(os.stat(intent.intent_path("k1")).st_mode)
    assert mode == 0o600
    assert intent.load("never-written") is None


def test_load_fails_closed_on_corruption():
    intent.mark_inflight("k2")
    path = intent.intent_path("k2")
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(GofileError, match="malformed"):
        intent.load("k2")
    path.write_text(json.dumps({"key": "other", "state": "done"}), encoding="utf-8")
    with pytest.raises(GofileError, match="unexpected shape"):
        intent.load("k2")


def test_save_rejects_bad_state_and_symlink(tmp_path):
    with pytest.raises(GofileError, match="state"):
        intent.save({"key": "k", "state": "weird"})
    intent.mark_inflight("k3")
    path = intent.intent_path("k3")
    path.unlink()
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps({"key": "k3", "state": "done", "result": {}}), encoding="utf-8")
    path.symlink_to(target)
    with pytest.raises(GofileError, match="symlink"):
        intent.load("k3")


def test_single_upload_replays_stored_result(tmp_path, monkeypatch, fake_service):
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0
    local = tmp_path / "once.bin"
    local.write_bytes(b"payload for idempotency")

    first, code, _ = engine.run(
        [
            "upload",
            str(local),
            "--token-file",
            str(key),
            "--auth-mode",
            "api",
            "--idempotency-key",
            "agent-retry-1",
            "--json",
        ]
    )
    assert code == 0 and first["ok"]
    file_id = first["data"]["file_id"]

    # Same key, same tree: the stored result comes back without a second upload.
    second, code, _ = engine.run(
        [
            "upload",
            str(local),
            "--token-file",
            str(key),
            "--auth-mode",
            "api",
            "--idempotency-key",
            "agent-retry-1",
            "--json",
        ]
    )
    assert code == 0 and second["ok"]
    assert second["data"]["file_id"] == file_id
    assert second["data"] == first["data"]
    assert any("Replayed" in warning for warning in second["warnings"])


def test_single_upload_inflight_intent_reruns(tmp_path, monkeypatch, fake_service):
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0
    local = tmp_path / "flaky.bin"
    local.write_bytes(b"crashed mid flight")
    intent.mark_inflight("crash-key", kind="single", plan_hash="h", dest="")
    envelope, code, _ = engine.run(
        [
            "upload",
            str(local),
            "--token-file",
            str(key),
            "--auth-mode",
            "api",
            "--idempotency-key",
            "crash-key",
            "--json",
        ]
    )
    assert code == 0 and envelope["ok"]
    assert intent.load("crash-key")["state"] == "done"


def test_idempotency_key_rejected_with_dry_run(tmp_path):
    from gofile_tool.cli import engine

    local = tmp_path / "x.txt"
    local.write_text("x")
    envelope, code, _ = engine.run(
        ["upload", str(local), "--dry-run", "--idempotency-key", "--json"]
    )
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "--idempotency-key" in envelope["error"]["message"]


def test_recursive_upload_replays_stored_result(tmp_path, monkeypatch):
    from gofile_tool.cli import engine

    client, root, directory = _job_fixture(tmp_path)
    monkeypatch.setattr(engine.runner, "Gofile", lambda **kw: client)
    args = [
        "up",
        str(root),
        "--recursive",
        "--folder-id",
        "dest",
        "--job-dir",
        str(directory),
        "--idempotency-key",
        "tree-key",
        "--json",
    ]
    first, code, _ = engine.run(args)
    assert code == 0 and first["ok"]
    uploads_before = client.upload.call_count

    second, code, _ = engine.run(args)
    assert code == 0 and second["ok"]
    assert second["data"] == first["data"]
    assert client.upload.call_count == uploads_before  # nothing re-sent
    assert any("Replayed" in warning for warning in second["warnings"])


def test_recursive_upload_uses_same_journal_on_retry(tmp_path, monkeypatch):
    from gofile_tool.cli import engine

    client, root, directory = _job_fixture(tmp_path)
    monkeypatch.setattr(engine.runner, "Gofile", lambda **kw: client)
    args = [
        "up",
        str(root),
        "--recursive",
        "--folder-id",
        "dest",
        "--job-dir",
        str(directory),
        "--idempotency-key",
        "resume-key",
        "--json",
    ]
    first, code, _ = engine.run(args)
    assert code == 0
    record = intent.load("resume-key")
    assert record["kind"] == "tree" and record["job_dir"] == str(directory)
    assert record["state"] == "done"
    # A different key re-runs the job; the existing journal resumes (files skipped).
    args2 = [
        "up",
        str(root),
        "--recursive",
        "--folder-id",
        "dest",
        "--job-dir",
        str(directory),
        "--resume",
        "--idempotency-key",
        "other-key",
        "--json",
    ]
    third, code, _ = engine.run(args2)
    assert code == 0 and third["ok"]
    assert intent.load("other-key")["state"] == "done"


def test_load_reports_unreadable_and_oversized_files(tmp_path):
    intent.mark_inflight("k-dir")
    path = intent.intent_path("k-dir")
    path.unlink()
    path.mkdir()  # reading a directory raises OSError
    with pytest.raises(GofileError, match="Cannot read"):
        intent.load("k-dir")
    path.rmdir()
    monkey_target = intent.intent_path("k-big")
    monkey_target.write_text("[" + "0" * 64 + "]", encoding="utf-8")
    import gofile_tool.transfers.intent as mod

    original = mod.MAX_INTENT_BYTES
    mod.MAX_INTENT_BYTES = 10
    try:
        with pytest.raises(GofileError, match="too large"):
            intent.load("k-big")
    finally:
        mod.MAX_INTENT_BYTES = original


def test_save_rejects_empty_key_and_oversized_result():
    with pytest.raises(GofileError, match="non-empty key"):
        intent.save({"key": "", "state": "done", "result": {}})
    import gofile_tool.transfers.intent as mod

    original = mod.MAX_INTENT_BYTES
    mod.MAX_INTENT_BYTES = 10
    try:
        with pytest.raises(GofileError, match="too large to store"):
            intent.mark_done("k-huge", {"blob": "x" * 100})
    finally:
        mod.MAX_INTENT_BYTES = original


def test_save_reports_directory_and_write_failures(tmp_path, monkeypatch):
    import gofile_tool.transfers.intent as mod

    # Parent of the state dir is a regular file: mkdir must fail.
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(mod, "_state_dir", lambda: blocker / "intents")
    with pytest.raises(GofileError, match="intent directory"):
        intent.save({"key": "k", "state": "inflight"})
    monkeypatch.undo()

    # replace fails and the temp cleanup unlink fails too: still one clear error.
    def broken_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", broken_replace)

    def broken_unlink(self, *args, **kwargs):
        raise OSError("unlink failed")

    monkeypatch.setattr(Path, "unlink", broken_unlink)
    with pytest.raises(GofileError, match="Cannot write idempotency intent"):
        intent.save({"key": "k2", "state": "inflight"})


def test_save_tolerates_chmod_failure(tmp_path, monkeypatch):
    def broken_chmod(path, mode):
        raise OSError("chmod unsupported")

    monkeypatch.setattr(os, "chmod", broken_chmod)
    intent.mark_inflight("k-chmod")  # must not raise
    assert intent.load("k-chmod")["state"] == "inflight"


def test_single_upload_verify_failure_leaves_intent_inflight(tmp_path, monkeypatch, fake_service):
    """A sampled-verification mismatch must not persist the intent as `done`.

    Otherwise a retry with the same key would replay the stored success without
    ever repeating the integrity check that just failed.
    """
    import gofile_tool.transfers.verify_sample as verify_sample_mod
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    _, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0
    local = tmp_path / "sampled.bin"
    local.write_bytes(b"verify my sample")
    monkeypatch.setattr(
        verify_sample_mod,
        "verify_sampled_upload",
        lambda *a, **k: {"sampled": 1, "mismatch": ["sampled.bin"], "seed": 0},
    )
    envelope, code, _ = engine.run(
        [
            "upload",
            str(local),
            "--token-file",
            str(key),
            "--auth-mode",
            "api",
            "--idempotency-key",
            "verify-key",
            "--verify-sample",
            "100",
            "--json",
        ]
    )
    assert code != 0
    assert envelope["error"]["code"] == "INTEGRITY_ERROR"
    record = intent.load("verify-key")
    assert record is not None and record["state"] == "inflight"


def test_recursive_partial_failure_leaves_intent_inflight(tmp_path, monkeypatch):
    """A tree run with `failed > 0` must not be saved as `done` before the raise."""
    from gofile_tool.cli import engine

    client, root, directory = _job_fixture(tmp_path)
    client.upload_tree = Mock(
        return_value={
            "files": [],
            "total": 1,
            "completed": 0,
            "failed": 1,
            "job_dir": str(directory),
        }
    )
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
            "--idempotency-key",
            "partial-key",
            "--json",
        ]
    )
    assert code != 0
    assert envelope["error"]["code"] == "PARTIAL_FAILURE"
    record = intent.load("partial-key")
    assert record is not None and record["state"] == "inflight"


def _json_lines(capsys) -> list[dict]:
    out = capsys.readouterr().out
    lines = []
    for raw in out.splitlines():
        raw = raw.strip()
        if raw.startswith("{"):
            try:
                parsed = json.loads(raw)
            except ValueError:
                continue
            if isinstance(parsed, dict):
                lines.append(parsed)
    return lines


def test_replay_single_emits_completion_events(tmp_path, monkeypatch, fake_service, capsys):
    """A replayed single upload still reports `file_done` to --stream-json."""
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    _, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0
    local = tmp_path / "streamed.bin"
    local.write_bytes(b"stream me twice")
    args = [
        "upload",
        str(local),
        "--token-file",
        str(key),
        "--auth-mode",
        "api",
        "--idempotency-key",
        "stream-key",
        "--stream-json",
        "--json",
    ]
    first, code, _ = engine.run(args)
    assert code == 0 and first["ok"]
    first_events = _json_lines(capsys)
    assert any(ev.get("event") == "file_done" for ev in first_events)

    second, code, _ = engine.run(args)
    assert code == 0 and second["ok"]
    second_events = _json_lines(capsys)
    done = [ev for ev in second_events if ev.get("event") == "file_done"]
    assert done, f"replay emitted no file_done: {second_events}"
    assert done[0].get("skipped") is True
    assert any("Replayed" in warning for warning in second["warnings"])


def test_replay_tree_emits_completion_events(tmp_path, monkeypatch, capsys):
    """A replayed tree run re-emits per-file and summary completion events."""
    from gofile_tool.cli import engine

    client, root, directory = _job_fixture(tmp_path)
    monkeypatch.setattr(engine.runner, "Gofile", lambda **kw: client)
    args = [
        "up",
        str(root),
        "--recursive",
        "--folder-id",
        "dest",
        "--job-dir",
        str(directory),
        "--idempotency-key",
        "tree-stream-key",
        "--stream-json",
        "--json",
    ]
    first, code, _ = engine.run(args)
    assert code == 0 and first["ok"]
    _json_lines(capsys)  # drain first-run events

    second, code, _ = engine.run(args)
    assert code == 0 and second["ok"]
    events = _json_lines(capsys)
    file_dones = [ev for ev in events if ev.get("event") == "file_done"]
    summaries = [ev for ev in events if ev.get("event") == "upload_done"]
    assert file_dones, f"tree replay emitted no file_done: {events}"
    assert summaries, f"tree replay emitted no upload_done: {events}"
    assert summaries[0].get("failed") == 0


def test_emit_replay_events_handles_skipped_junk_and_single_results(capsys):
    """Replay events cover skipped files, defensive junk, and single-file results."""
    from argparse import Namespace

    from gofile_tool.cli.commands import _emit_replay_events

    args = Namespace(target="tree-src", stream_json=True)
    _emit_replay_events(
        args,
        {
            "files": [
                {"file": "a.bin", "ok": True, "skipped": True, "file_id": "f1"},
                {"file": "b.bin", "ok": True, "skipped": False, "file_id": "f2"},
                "not-a-dict",
                42,
            ],
            "failed": 1,
        },
    )
    events = [
        json.loads(line)
        for line in capsys.readouterr().out.splitlines()
        if line.strip().startswith("{")
    ]
    file_dones = [ev for ev in events if ev.get("event") == "file_done"]
    assert len(file_dones) == 2  # junk records are skipped
    summary = next(ev for ev in events if ev.get("event") == "upload_done")
    assert summary["uploaded"] == 1 and summary["skipped"] == 1 and summary["failed"] == 1

    # Single-file replay (no `files` list) still reports one completion.
    _emit_replay_events(args, {"ok": True, "file_id": "s1", "size": 9, "sha256": "ab"})
    single = [
        json.loads(line)
        for line in capsys.readouterr().out.splitlines()
        if line.strip().startswith("{")
    ]
    assert single[0]["event"] == "file_done"
    assert single[0]["skipped"] is True and single[0]["file_id"] == "s1"

    # Without --stream-json nothing is printed at all.
    quiet = Namespace(target="x", stream_json=False)
    _emit_replay_events(quiet, {"files": [{"file": "c.bin"}], "failed": 0})
    assert capsys.readouterr().out == ""


def test_idempotency_key_reuse_for_different_upload_is_rejected(
    tmp_path, monkeypatch, fake_service
):
    """A key that already completed another request must not replay its result."""
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    _, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0
    first_file = tmp_path / "one.bin"
    first_file.write_bytes(b"first payload")
    args_base = [
        "upload",
        "--token-file",
        str(key),
        "--auth-mode",
        "api",
        "--idempotency-key",
        "shared-key",
        "--json",
    ]
    first, code, _ = engine.run([args_base[0], str(first_file), *args_base[1:]])
    assert code == 0 and first["ok"]

    # Different content under the same key: plan_hash mismatches → reject.
    second_file = tmp_path / "two.bin"
    second_file.write_bytes(b"second payload, different bytes")
    envelope, code, _ = engine.run([args_base[0], str(second_file), *args_base[1:]])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "idempotency-key" in envelope["error"]["message"]


def test_idempotency_public_toggle_is_rejected(tmp_path, monkeypatch, fake_service):
    """Toggling --public under the same key must not replay the old result."""
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    _, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0
    payload = tmp_path / "vis.bin"
    payload.write_bytes(b"visibility payload")
    args_base = [
        "upload",
        str(payload),
        "--token-file",
        str(key),
        "--auth-mode",
        "api",
        "--idempotency-key",
        "vis-key",
        "--json",
    ]
    first, code, _ = engine.run([*args_base, "--public"])
    assert code == 0 and first["ok"]
    # Same source, same destination, flipped visibility: reject, do not replay.
    envelope, code, _ = engine.run(args_base)
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "public mismatch" in envelope["error"]["message"]


def test_idempotency_replay_rejects_intent_without_visibility(tmp_path, monkeypatch, fake_service):
    """Intents stored before visibility was recorded must not replay blind."""
    from gofile_tool.cli import engine
    from gofile_tool.transfers import intent

    key = tmp_path / "guest.key"
    _, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0
    payload = tmp_path / "legacy.bin"
    payload.write_bytes(b"legacy visibility payload")
    args_base = [
        "upload",
        str(payload),
        "--token-file",
        str(key),
        "--auth-mode",
        "api",
        "--idempotency-key",
        "legacy-vis-key",
        "--json",
    ]
    first, code, _ = engine.run(args_base)
    assert code == 0 and first["ok"]
    # Simulate a record written before `public` was part of the fingerprint.
    record = intent.load("legacy-vis-key")
    assert record is not None
    record.pop("public", None)
    intent.save(record)
    envelope, code, _ = engine.run(args_base)
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "visibility" in envelope["error"]["message"]


def test_inflight_rerun_warns_about_uncertain_prior_attempt(tmp_path, monkeypatch, fake_service):
    """Resuming an inflight key works, but the operator is told it may already exist."""
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    _, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0
    local = tmp_path / "maybe.bin"
    local.write_bytes(b"crashed mid flight before")
    intent.mark_inflight("uncertain-key", kind="single", plan_hash="h", dest="")
    envelope, code, _ = engine.run(
        [
            "upload",
            str(local),
            "--token-file",
            str(key),
            "--auth-mode",
            "api",
            "--idempotency-key",
            "uncertain-key",
            "--json",
        ]
    )
    assert code == 0 and envelope["ok"]
    assert any("unfinished prior attempt" in w for w in envelope["warnings"])
    assert intent.load("uncertain-key")["state"] == "done"


def test_replay_or_none_handles_odd_states_and_missing_expect():
    """A done record without a result falls back to a fresh run; `expect` is optional."""
    from gofile_tool.cli.commands import _replay_or_none

    envelope: dict = {"warnings": []}
    # Craft a record the store would never write: `done` but no `result`.
    path = intent.intent_path("odd-state")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"key": "odd-state", "state": "done"}), encoding="utf-8")
    assert _replay_or_none("odd-state", envelope) is None

    # Well-formed record without fingerprint expectations: replay succeeds and
    # the fingerprint loop (expect falsy) is skipped.
    intent.mark_inflight("plain-key", kind="single", plan_hash="h", dest="")
    intent.mark_done(
        "plain-key", {"ok": True, "file_id": "f9"}, kind="single", plan_hash="h", dest=""
    )
    replayed = _replay_or_none("plain-key", envelope)
    assert replayed is not None and replayed["file_id"] == "f9"
    assert any("Replayed" in w for w in envelope["warnings"])
