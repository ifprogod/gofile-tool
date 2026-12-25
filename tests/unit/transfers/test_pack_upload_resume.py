"""pack-upload resume journal: trust rules, folder reuse, and the `--no-resume` opt-out (issue #81)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import GofileError
from gofile_tool.transfers import pack
from gofile_tool.transfers.pack import upload as upload_mod
from tests.support.repo_client import DirectUnpackClient

PART = 1 << 20  # 1 MiB chunks keep the fixtures small and the plan obvious


def _make_src(tmp_path: Path, name: str = "resume.bin", parts: int = 3) -> Path:
    src = tmp_path / name
    src.write_bytes((b"gft-resume-pattern-0123456789" * ((PART * parts) // 29 + 1))[: PART * parts])
    return src


def _digest(src: Path) -> str:
    return hashlib.sha256(src.read_bytes()).hexdigest()


def _upload(client: Any, src: Path, **kwargs: Any) -> dict[str, Any]:
    return pack.pack_upload(
        client,
        src,
        folder_id="root1",
        chunk_size=PART,
        compression="off",
        workers=2,
        **kwargs,
    )


def _drop_remote_part(client: Any, pack_folder: str, part_name: str) -> None:
    folder = client.folders[pack_folder]
    for cid, entry in list(folder["children"].items()):
        if str(entry["name"]) == part_name:
            del folder["children"][cid]
            client.files_by_id.pop(cid, None)
            return
    raise AssertionError(f"remote part {part_name} not found")


def test_resume_skips_verified_parts_and_reuploads_a_missing_one(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)

    first = _upload(client, src)
    assert first["resumed_parts"] == 0
    assert first["part_count"] == 3
    journal = upload_mod._resume_journal_path(_digest(src))
    assert journal.is_file()

    _drop_remote_part(client, first["pack_folder_id"], f"{src.name}.part.000001")

    progress: list[tuple[int, int | None]] = []
    second = _upload(
        client, src, progress_callback=lambda done, total: progress.append((done, total))
    )
    assert second["resumed_parts"] == 2
    assert progress and progress[-1] == (PART * 3, PART * 3)
    assert second["pack_folder_id"] == first["pack_folder_id"]  # same folder reused
    names = {str(e["name"]) for e in client.folders[second["pack_folder_id"]]["children"].values()}
    assert f"{src.name}.part.000001" in names  # the missing part is back

    out = tmp_path / "out"
    done = pack.pack_download(client, second["pack_folder_id"], out, direct_unpack=False)
    assert done["ok"] is True
    assert (out / src.name).read_bytes() == src.read_bytes()


def test_no_resume_reuploads_everything(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src)
    assert first["resumed_parts"] == 0

    second = _upload(client, src, resume=False)
    assert second["resumed_parts"] == 0
    # Without resume there is no folder reuse: a fresh pack folder is created.
    assert second["pack_folder_id"] != first["pack_folder_id"]


def test_changed_source_never_reuses_the_old_journal(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src)

    src.write_bytes(os.urandom(3 * PART))
    second = _upload(client, src)
    assert second["resumed_parts"] == 0
    assert second["pack_folder_id"] != first["pack_folder_id"]


def test_tampered_part_digest_reuploads_into_the_same_folder(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src)

    journal = upload_mod._resume_journal_path(_digest(src))
    lines = journal.read_text(encoding="utf-8").splitlines()
    entry = json.loads(lines[1])
    entry["sha256"] = "0" * 64
    lines[1] = json.dumps(entry)
    journal.write_text("\n".join(lines) + "\n", encoding="utf-8")

    second = _upload(client, src)
    # The folder is alive so it is reused; only the tampered entry fails the
    # fresh-digest check and is re-uploaded (the stale remote copy is dropped).
    assert second["pack_folder_id"] == first["pack_folder_id"]
    assert second["resumed_parts"] == 2
    out = tmp_path / "out2"
    done = pack.pack_download(client, second["pack_folder_id"], out, direct_unpack=False)
    assert done["ok"] is True
    assert (out / src.name).read_bytes() == src.read_bytes()


def test_non_uuid_journal_identifiers_are_ignored(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src)

    journal = upload_mod._resume_journal_path(_digest(src))
    lines = journal.read_text(encoding="utf-8").splitlines()
    entry = json.loads(lines[0])
    entry["file_id"] = "bad/id with spaces"
    lines[0] = json.dumps(entry)
    journal.write_text("\n".join(lines) + "\n", encoding="utf-8")

    second = _upload(client, src)
    # Only line0 was dropped: the other two parts still resume.
    assert second["resumed_parts"] == 2
    assert second["pack_folder_id"] == first["pack_folder_id"]


def test_stale_remote_size_triggers_a_single_reupload(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src)

    victim_name = f"{src.name}.part.000002"
    for cid, entry in client.folders[first["pack_folder_id"]]["children"].items():
        if str(entry["name"]) == victim_name:
            client.files_by_id[cid]["size"] += 1
            break
    else:
        raise AssertionError("victim part not found")

    second = _upload(client, src)
    assert second["resumed_parts"] == 2
    assert second["pack_folder_id"] == first["pack_folder_id"]


def test_deleted_pack_folder_starts_a_fresh_pack(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src)
    del client.folders[first["pack_folder_id"]]

    second = _upload(client, src)
    assert second["resumed_parts"] == 0
    assert second["pack_folder_id"] != first["pack_folder_id"]


def test_single_pass_packs_never_read_or_write_the_journal(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src, single_pass=True)
    assert first["resumed_parts"] == 0
    assert not upload_mod._resume_journal_path(_digest(src)).is_file()

    second = _upload(client, src, single_pass=True)
    assert second["resumed_parts"] == 0


def test_malformed_journal_lines_are_skipped(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src)

    journal = upload_mod._resume_journal_path(_digest(src))
    good = journal.read_text(encoding="utf-8")

    def _line(**overrides: Any) -> str:
        base = {
            "source_sha256": _digest(src),
            "chunk_size": PART,
            "index": 0,
            "name": "x",
            "sha256": "a" * 64,
            "remote_size": 1,
            "file_id": "8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e",
            "pack_folder_id": "8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e",
        }
        base.update(overrides)
        return json.dumps(base)

    junk = "\n".join(
        [
            "{not json",
            "[1, 2, 3]",  # not an object
            json.dumps(
                {"source_sha256": _digest(src), "chunk_size": PART, "index": 0}
            ),  # no fields
            _line(source_sha256="f" * 64),  # foreign digest
            _line(chunk_size=PART + 1),  # wrong chunk size
            _line(index="x"),  # non-integer index
            _line(index=-1),  # negative index
            _line(pack_folder_id="bad/id with spaces"),  # non-identifier folder
            "",
        ]
    )
    journal.write_text(junk + good, encoding="utf-8")

    second = _upload(client, src)
    assert second["resumed_parts"] == 3
    assert second["pack_folder_id"] == first["pack_folder_id"]


def test_tokenless_fresh_upload_provisions_in_ensure_parent(tmp_path: Path) -> None:
    """A fresh (non-resume) upload with no token provisions the account at parent creation."""
    client = DirectUnpackClient()
    client.token = ""
    src = _make_src(tmp_path, parts=1)
    result = _upload(client, src, resume=False)
    assert result["ok"] is True
    assert client.token


def test_journal_write_failure_does_not_fail_the_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom() -> Path:
        raise OSError("state dir unavailable")

    monkeypatch.setattr(upload_mod, "state_dir", _boom)
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    result = _upload(client, src)
    assert result["ok"] is True
    assert result["resumed_parts"] == 0


def test_journal_trim_keeps_only_the_recent_lines(tmp_path: Path) -> None:
    digest = "b" * 64
    path = upload_mod._resume_journal_path(digest)
    path.parent.mkdir(parents=True, exist_ok=True)
    filler = "\n".join(json.dumps({"pad": "x" * 180}) for _ in range(6000))
    path.write_text(filler + "\n", encoding="utf-8")
    assert path.stat().st_size > upload_mod._RESUME_MAX_BYTES

    upload_mod._journal_append_part(digest, PART, {"index": 0, "name": "p", "sha256": "c" * 64})
    kept = path.read_text(encoding="utf-8").splitlines()
    assert len(kept) <= upload_mod._RESUME_KEEP_LINES + 1
    assert json.loads(kept[-1])["name"] == "p"


def test_verify_resume_candidate_rejects_each_distrust_path(tmp_path: Path) -> None:
    src = _make_src(tmp_path, parts=1)
    candidate: dict[str, Any] = {
        "index": 0,
        "name": "resume.bin.part.000000",
        "size": PART,
        "sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
        "md5": None,
        "file_id": "8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e",
        "pack_folder_id": "8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e",
        "remote_size": PART,
    }
    remote = {
        "data": {
            "type": "file",
            "name": candidate["name"],
            "size": PART,
        }
    }

    class Fake:
        def info(self, code: str) -> dict[str, Any]:
            return remote

    fake = Fake()
    # size recorded in the journal disagrees with the spec length
    assert upload_mod._verify_resume_candidate(fake, {**candidate, "size": 1}, src, 0, PART) is None
    # a short source read cannot produce the recorded digest
    assert upload_mod._verify_resume_candidate(fake, candidate, src, 0, PART * 4) is None
    # a changed source digest invalidates the entry
    assert (
        upload_mod._verify_resume_candidate(fake, {**candidate, "sha256": "0" * 64}, src, 0, PART)
        is None
    )

    # info() raising (revoked token, rate limit) distrusts the entry
    class Boom:
        def info(self, code: str) -> dict[str, Any]:
            raise GofileError("ACCESS_DENIED", "denied")

    assert upload_mod._verify_resume_candidate(Boom(), candidate, src, 0, PART) is None
    # a folder-shaped, renamed, resized, or empty response distrusts the entry
    for bad in (
        {"data": {"type": "folder", "name": candidate["name"], "size": PART}},
        {"data": {"type": "file", "name": "other.bin", "size": PART}},
        {"data": {"type": "file", "name": candidate["name"], "size": 7}},
        {"data": None},
    ):
        remote.clear()
        remote.update(bad)
        assert upload_mod._verify_resume_candidate(Fake(), candidate, src, 0, PART) is None
    # the happy path rebuilds the manifest entry, carrying optional fields
    remote.clear()
    remote.update(
        {
            "data": {
                "type": "file",
                "name": candidate["name"],
                "size": PART,
            }
        }
    )
    rebuilt = upload_mod._verify_resume_candidate(
        Fake(),
        {**candidate, "codec": "deflate", "wire_size": 10, "shard_code": "shard1"},
        src,
        0,
        PART,
    )
    assert rebuilt is not None
    assert rebuilt["codec"] == "deflate"
    assert rebuilt["wire_size"] == 10
    assert rebuilt["shard_code"] == "shard1"
    assert rebuilt["offset"] == 0 and rebuilt["size"] == PART
    # without optional fields they stay absent
    plain = upload_mod._verify_resume_candidate(Fake(), candidate, src, 0, PART)
    assert plain is not None
    assert "codec" not in plain and "wire_size" not in plain and "shard_code" not in plain


def test_resume_folder_picks_the_majority_folder() -> None:
    a = "8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e"
    b = "9c9d0e1f-3a4b-4c5d-ad6e-7f8a9b0c1d2e"
    candidates = {
        0: {"pack_folder_id": a},
        1: {"pack_folder_id": a},
        2: {"pack_folder_id": b},
    }
    assert upload_mod._resume_folder(candidates) == a


def test_folder_alive_is_false_when_info_raises(tmp_path: Path) -> None:
    class Boom:
        def info(self, code: str) -> dict[str, Any]:
            raise GofileError("NOT_FOUND", "gone")

    assert upload_mod._folder_alive(Boom(), "8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e") is False


def test_verify_resume_candidate_handles_a_truncated_source(tmp_path: Path) -> None:
    """A source that shrank under the journal returns None instead of looping."""
    src = _make_src(tmp_path, parts=1)
    candidate: dict[str, Any] = {
        "index": 0,
        "name": "resume.bin.part.000000",
        "size": PART,
        "sha256": "a" * 64,
        "md5": None,
        "file_id": "file1",
        "pack_folder_id": "dir1",
        "remote_size": PART,
    }

    class Fake:
        def info(self, code: str) -> dict[str, Any]:
            return {"data": {"type": "file", "name": candidate["name"], "size": PART}}

    # size matches the spec, but the file ends before offset+length
    assert upload_mod._verify_resume_candidate(Fake(), candidate, src, PART - 100, PART) is None


def test_resume_creates_the_token_when_missing(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src)
    client.token = ""  # token gone (session expiry) — resume re-provisions
    second = _upload(client, src)
    assert second["ok"] is True
    assert second["resumed_parts"] == 3
    assert second["pack_folder_id"] == first["pack_folder_id"]


def test_stale_part_delete_failure_still_reuploads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src)
    victim = f"{src.name}.part.000002"
    for cid, entry in client.folders[first["pack_folder_id"]]["children"].items():
        if str(entry["name"]) == victim:
            client.files_by_id[cid]["size"] += 1
            break
    else:
        raise AssertionError("victim part not found")

    def _denied(ids: Any) -> dict[str, Any]:
        raise GofileError("ACCESS_DENIED", "delete denied")

    monkeypatch.setattr(client, "delete", _denied)
    second = _upload(client, src)
    assert second["resumed_parts"] == 2
    assert second["pack_folder_id"] == first["pack_folder_id"]


def test_manifest_cleanup_survives_walk_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src)

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise GofileError("RATE_LIMITED", "walk denied")

    monkeypatch.setattr(client, "walk", _boom)
    second = _upload(client, src)
    assert second["resumed_parts"] == 3
    assert second["pack_folder_id"] == first["pack_folder_id"]


def test_manifest_cleanup_survive_delete_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    first = _upload(client, src)

    def _denied(ids: Any) -> dict[str, Any]:
        raise GofileError("ACCESS_DENIED", "delete denied")

    monkeypatch.setattr(client, "delete", _denied)
    second = _upload(client, src)
    assert second["resumed_parts"] == 3
    assert second["pack_folder_id"] == first["pack_folder_id"]
    # the old manifest is still there (cleanup failed) but the upload succeeded
    manifests = [
        e
        for e in client.folders[second["pack_folder_id"]]["children"].values()
        if str(e["name"]).endswith(upload_mod.MANIFEST_SUFFIX)
    ]
    assert manifests  # duplicate tolerated; download picks the newest by name


def test_interrupted_upload_resumes_every_completed_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The issue's scenario: die between parts and manifest, resume on the next run."""
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    real_manifest = upload_mod._upload_pack_manifest
    calls = {"n": 0}

    def _flaky(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise GofileError("RATE_LIMITED", "manifest upload denied")
        return real_manifest(*args, **kwargs)

    monkeypatch.setattr(upload_mod, "_upload_pack_manifest", _flaky)
    with pytest.raises(GofileError, match="manifest upload denied"):
        _upload(client, src)

    # the parts landed and were journaled before the manifest died
    assert upload_mod._resume_journal_path(_digest(src)).is_file()
    monkeypatch.setattr(upload_mod, "_upload_pack_manifest", real_manifest)

    first_line = (
        upload_mod._resume_journal_path(_digest(src)).read_text(encoding="utf-8").splitlines()[0]
    )
    pack_folder = json.loads(first_line)["pack_folder_id"]

    second = _upload(client, src)
    assert second["resumed_parts"] == 3
    assert second["pack_folder_id"] == pack_folder

    out = tmp_path / "out"
    done = pack.pack_download(client, second["pack_folder_id"], out, direct_unpack=False)
    assert done["ok"] is True
    assert (out / src.name).read_bytes() == src.read_bytes()


def test_cli_no_resume_flag_reaches_pack_upload(tmp_path, monkeypatch) -> None:
    from gofile_tool.cli.parser import build_parser

    src = _make_src(tmp_path)
    parser = build_parser()
    action = next(a for a in parser._actions if "--no-resume" in getattr(a, "option_strings", ()))
    assert action.dest == "no_resume"

    captured: dict[str, Any] = {}

    def fake_pack_upload(client, source_path, **kwargs):
        captured.update(kwargs)
        return {"ok": True}

    monkeypatch.setattr("gofile_tool.transfers.pack.pack_upload", fake_pack_upload)
    from gofile_tool.cli.extended_commands.dispatch import _cmd_pack_upload

    args = parser.parse_args(["pack-upload", str(src), "--no-resume"])
    _cmd_pack_upload(object(), args)
    assert captured["resume"] is False

    args_default = parser.parse_args(["pack-upload", str(src)])
    _cmd_pack_upload(object(), args_default)
    assert captured["resume"] is True


def test_sdk_pack_upload_forwards_resume(monkeypatch) -> None:
    from gofile_tool import Gofile

    captured: dict[str, Any] = {}

    def fake_pack_upload(client, source_path, **kwargs):
        captured.update(kwargs)
        return {"ok": True}

    monkeypatch.setattr("gofile_tool.client.pack.pack_upload", fake_pack_upload)
    Gofile(token="synthetic-owner").pack_upload("x.bin", resume=False)
    assert captured["resume"] is False
    Gofile(token="synthetic-owner").pack_upload("x.bin")
    assert captured["resume"] is True


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_resume_journal_is_owner_only_and_tightened(tmp_path):
    """#128: journal file0600, state dir0700; loose files fixed on next append."""
    import stat

    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    _upload(client, src)

    journal = upload_mod._resume_journal_path(_digest(src))
    assert journal.is_file()
    assert stat.S_IMODE(journal.stat().st_mode) == 0o600
    assert stat.S_IMODE(journal.parent.stat().st_mode) == 0o700

    # A pre-existing looser file is normalized on the next append (best-effort).
    os.chmod(journal, 0o644)
    upload_mod._journal_append_part(
        _digest(src),
        upload_mod.DEFAULT_CHUNK_BYTES,
        {
            "source_name": "src",
            "source_size": 0,
            "part_index": 0,
            "part_name": "x",
            "part_size": 0,
            "part_sha256": "0" * 64,
            "remote_file_id": "file1",
            "file_size": 0,
        },
    )
    assert stat.S_IMODE(journal.stat().st_mode) == 0o600


def test_resume_lock_serializes_and_releases(tmp_path: Path) -> None:
    import threading
    import time

    digest = "a" * 64
    order: list[str] = []
    started = threading.Event()

    def holder() -> None:
        with upload_mod._resume_lock(digest, wait=5):
            order.append("holder-in")
            started.set()
            time.sleep(0.2)
            order.append("holder-out")

    thread = threading.Thread(target=holder)
    thread.start()
    assert started.wait(5)
    with upload_mod._resume_lock(digest, wait=5):
        order.append("second-in")
    thread.join()
    assert order == ["holder-in", "holder-out", "second-in"]


def test_resume_lock_times_out_with_busy(tmp_path: Path) -> None:
    import threading
    import time

    digest = "b" * 64
    holding = threading.Event()
    release = threading.Event()
    errors: list[BaseException] = []

    def holder() -> None:
        with upload_mod._resume_lock(digest, wait=5):
            holding.set()
            release.wait(5)

    def contender() -> None:
        holding.wait(5)
        try:
            with upload_mod._resume_lock(digest, wait=0):
                errors.append(AssertionError("lock acquired while held"))
        except BaseException as exc:  # noqa: BLE001 - the test asserts the exact type below
            errors.append(exc)

    for target in (holder, contender):
        thread = threading.Thread(target=target)
        thread.start()
        if target is contender:
            thread.join(10)
        else:
            while not holding.is_set() and thread.is_alive():
                time.sleep(0.01)
    release.set()
    assert len(errors) == 1
    assert isinstance(errors[0], GofileError)
    assert errors[0].code == "BUSY" and errors[0].retryable is True
    assert "--no-resume" in str(errors[0])


def test_stale_lock_file_from_a_killed_process_does_not_block(tmp_path: Path) -> None:
    from gofile_tool.telemetry import state_dir

    digest = "c" * 64
    lock_path = upload_mod._resume_lock_path(digest)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text("", encoding="utf-8")
    assert lock_path == state_dir() / f"gft.pack-resume.{digest}.lock"
    with upload_mod._resume_lock(digest, wait=0):
        pass
    assert lock_path.exists()


def test_pack_upload_takes_the_lock_for_the_resume_decision(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src = _make_src(tmp_path)
    acquired: list[str] = []
    original = upload_mod._resume_lock

    def counting(digest: str, wait: float = 5.0) -> Any:
        acquired.append(digest)
        return original(digest, wait)

    upload_mod._resume_lock = counting
    try:
        _upload(client, src)
    finally:
        upload_mod._resume_lock = original
    assert acquired[0] == _digest(src)
    # one decision plus one append per uploaded part
    assert len(acquired) == 4


def test_journal_append_is_skipped_when_the_lock_stays_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    digest = "d" * 64
    journal = upload_mod._resume_journal_path(digest)

    def busy(digest: str, wait: float = 5.0) -> Any:
        raise GofileError("BUSY", "held elsewhere", retryable=True)

    monkeypatch.setattr(upload_mod, "_resume_lock", busy)
    upload_mod._journal_append_part(digest, PART, {"part": 0})
    assert not journal.exists()


def test_resume_lock_is_disabled_when_the_state_dir_is_unusable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom() -> Path:
        raise OSError("state dir unavailable")

    monkeypatch.setattr(upload_mod, "state_dir", _boom)
    ran = False
    with upload_mod._resume_lock("e" * 64, wait=0):
        ran = True
    assert ran
