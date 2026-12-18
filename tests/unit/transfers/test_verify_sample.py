"""Post-upload hash sampling: deterministic selection, retries, and mismatch reports."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers.verify_sample import select_sample, verify_sampled_upload


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeDownloadClient:
    """Returns one downloaded file per content id from an in-memory blob store."""

    def __init__(self, blobs: dict[str, bytes], fail_ids: set[str] | None = None):
        self.blobs = blobs
        self.fail_ids = fail_ids or set()
        self.calls: list[str] = []

    def download(self, code, outdir, **kwargs):
        self.calls.append(code)
        if code in self.fail_ids:
            raise GofileError("NETWORK_ERROR", "boom", retryable=True)
        target = Path(outdir) / f"{code}.bin"
        target.write_bytes(self.blobs[code])
        return [{"file": target.name, "path": str(target), "ok": True}]


def test_select_sample_bounds_and_determinism():
    assert select_sample(0, 100, 0) == []
    assert select_sample(10, 0, 0) == []
    first = select_sample(10, 30, seed=7)
    assert first == select_sample(10, 30, seed=7)
    assert first != select_sample(10, 30, seed=8)
    assert first == sorted(first)
    assert all(0 <= index < 10 for index in first)


def test_select_sample_always_covers_at_least_one():
    assert select_sample(100, 0.4, seed=0) == select_sample(100, 0.4, seed=0)
    assert len(select_sample(100, 0.4, seed=0)) == 1
    assert len(select_sample(3, 100, seed=0)) == 3


def test_select_sample_rejects_out_of_range_percent():
    with pytest.raises(GofileError, match="between 0 and 100"):
        select_sample(5, 101, 0)
    with pytest.raises(GofileError, match="between 0 and 100"):
        select_sample(5, -1, 0)


def test_verify_sample_all_hashes_match():
    payload = b"correct bytes"
    record = {"file": "a.bin", "file_id": "id1", "sha256": _sha(payload)}
    client = FakeDownloadClient({"id1": payload})
    report = verify_sampled_upload(client, [record], percent=100, seed=0)
    assert report["sampled"] == 1 and report["ok"] == 1
    assert report["mismatch"] == [] and report["retried"] == 0


def test_verify_sample_mismatch_survives_retries():
    record = {"file": "a.bin", "file_id": "id1", "sha256": _sha(b"expected")}
    client = FakeDownloadClient({"id1": b"corrupted!!"})
    report = verify_sampled_upload(client, [record], percent=100, seed=0, retries=1)
    assert report["sampled"] == 1 and report["ok"] == 0
    assert report["retried"] == 1
    entry = report["mismatch"][0]
    assert entry["expected"] == _sha(b"expected")
    assert entry["actual"] == _sha(b"corrupted!!")
    assert entry["reason"] == "hash mismatch after re-download"


def test_verify_sample_retries_clear_transient_failures():
    payload = b"flaky but fine"
    record = {"file": "a.bin", "file_id": "id1", "sha256": _sha(payload)}
    client = FakeDownloadClient({"id1": payload})
    # first attempt raises, second succeeds: fail once then heal
    original = client.download
    state = {"failed": False}

    def once(code, outdir, **kwargs):
        if not state["failed"]:
            state["failed"] = True
            raise GofileError("NETWORK_ERROR", "blip", retryable=True)
        return original(code, outdir, **kwargs)

    client.download = once  # type: ignore[method-assign]
    report = verify_sampled_upload(client, [record], percent=100, seed=0, retries=1)
    assert report["ok"] == 1 and report["retried"] == 1 and report["mismatch"] == []


def test_verify_sample_download_error_reported():
    record = {"file": "a.bin", "file_id": "gone", "sha256": _sha(b"x")}
    client = FakeDownloadClient({}, fail_ids={"gone"})
    report = verify_sampled_upload(client, [record], percent=100, seed=0, retries=0)
    assert report["mismatch"][0]["reason"] == "download failed: NETWORK_ERROR"


def test_verify_sample_missing_file_id_and_hash_paths(tmp_path):
    no_id = {"file": "a.bin", "sha256": _sha(b"x")}
    no_hash = {"file": "missing.bin", "file_id": "id2"}
    client = FakeDownloadClient({"id2": b"whatever"})
    report = verify_sampled_upload(
        client, [no_id, no_hash], percent=100, seed=0, source_root=str(tmp_path)
    )
    reasons = {entry["reason"] for entry in report["mismatch"]}
    assert "record has no file_id" in reasons
    assert "no expected hash available" in reasons


def test_verify_sample_falls_back_to_local_file_hash(tmp_path):
    local = tmp_path / "stored.bin"
    payload = b"local source of truth"
    local.write_bytes(payload)
    record = {"file": "stored.bin", "file_id": "id9"}  # no recorded sha256
    client = FakeDownloadClient({"id9": payload})
    report = verify_sampled_upload(client, [record], percent=100, seed=0, source_root=str(tmp_path))
    assert report["ok"] == 1 and report["mismatch"] == []


def test_verify_sample_zero_percent_is_noop():
    client = FakeDownloadClient({})
    report = verify_sampled_upload(client, [{"file": "a", "file_id": "x"}], percent=0)
    assert report["sampled"] == 0 and client.calls == []


def test_cli_rejects_verify_sample_with_dry_run(tmp_path):
    from gofile_tool.cli import engine

    local = tmp_path / "x.txt"
    local.write_text("x")
    envelope, code, _ = engine.run(
        ["upload", str(local), "--dry-run", "--verify-sample", "10", "--json"]
    )
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "--verify-sample" in envelope["error"]["message"]


def test_cli_rejects_seed_without_sample(tmp_path):
    from gofile_tool.cli import engine

    local = tmp_path / "x.txt"
    local.write_text("x")
    envelope, code, _ = engine.run(
        ["upload", str(local), "--dry-run", "--verify-sample-seed", "3", "--json"]
    )
    assert code == 2
    assert "--verify-sample-seed requires --verify-sample" in envelope["error"]["message"]


def test_cli_rejects_out_of_range_percent(tmp_path):
    from gofile_tool.cli import engine

    local = tmp_path / "x.txt"
    local.write_text("x")
    envelope, code, _ = engine.run(["upload", str(local), "--verify-sample", "150", "--json"])
    assert code == 2
    assert "between 0 and 100" in envelope["error"]["message"]


def test_cli_rejects_non_finite_percent(tmp_path):
    """NaN slips through both range comparisons; it must fail before uploading."""
    from gofile_tool.cli import engine

    local = tmp_path / "x.txt"
    local.write_text("x")
    # `nan`/`inf` parse as floats and must be range-rejected; `-inf` reads as an
    # option token to argparse and is rejected one layer earlier — either way
    # the command exits 2 with INVALID_INPUT, never reaching the upload.
    for bad in ("nan", "inf"):
        envelope, code, _ = engine.run(["upload", str(local), "--verify-sample", bad, "--json"])
        assert code == 2, bad
        assert envelope["error"]["code"] == "INVALID_INPUT", bad
        assert "between 0 and 100" in envelope["error"]["message"]
    envelope, code, _ = engine.run(["upload", str(local), "--verify-sample", "-inf", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "--verify-sample" in envelope["error"]["message"]


def test_cli_upload_reports_verified_sample(tmp_path, fake_service, monkeypatch):
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0 and created["ok"]
    local = tmp_path / "sample-me.bin"
    local.write_bytes(b"payload for sampling")
    envelope, code, _ = engine.run(
        [
            "upload",
            str(local),
            "--token-file",
            str(key),
            "--auth-mode",
            "api",
            "--verify-sample",
            "100",
            "--json",
        ]
    )
    assert code == 0 and envelope["ok"]
    report = envelope["data"]["verify_sample"]
    assert report["sampled"] == 1 and report["ok"] == 1 and report["mismatch"] == []


def test_cli_upload_sample_mismatch_exits_integrity_error(tmp_path, fake_service, monkeypatch):
    from gofile_tool import Gofile
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0 and created["ok"]
    local = tmp_path / "sample-me.bin"
    local.write_bytes(b"payload for sampling")

    original_download = Gofile.download

    def corrupt(self, code, outdir, **kwargs):
        result = original_download(self, code, outdir, **kwargs)
        for record in result:
            if record.get("path"):
                Path(record["path"]).write_bytes(b"rotten bytes on purpose")
        return result

    monkeypatch.setattr(Gofile, "download", corrupt)
    envelope, code, _ = engine.run(
        [
            "upload",
            str(local),
            "--token-file",
            str(key),
            "--auth-mode",
            "api",
            "--verify-sample",
            "100",
            "--json",
        ]
    )
    assert code == 5
    assert envelope["error"]["code"] == "INTEGRITY_ERROR"
    report = envelope["data"]["verify_sample"]
    assert report["sampled"] == 1 and report["mismatch"]
    assert report["mismatch"][0]["actual"] == _sha(b"rotten bytes on purpose")


class OddDownloadClient:
    """Returns shaped-but-unusable download records for each failure branch."""

    def __init__(self, mode: str):
        self.mode = mode

    def download(self, code, outdir, **kwargs):
        if self.mode == "empty":
            return []
        if self.mode == "failed":
            return [{"file": "x", "path": str(Path(outdir) / "x"), "ok": False}]
        if self.mode == "no_path":
            return [{"file": "x", "ok": True}]
        if self.mode == "missing_file":
            return [{"file": "x", "path": str(Path(outdir) / "absent.bin"), "ok": True}]
        raise AssertionError(self.mode)


@pytest.mark.parametrize(
    "mode, reason",
    [
        ("empty", "expected exactly one downloaded file, got 0"),
        ("failed", "download reported failure"),
        ("no_path", "download record has no local path"),
        ("missing_file", "cannot read downloaded file"),
    ],
)
def test_verify_sample_download_branches(mode, reason):
    record = {"file": "a.bin", "file_id": "id1", "sha256": _sha(b"x")}
    report = verify_sampled_upload(
        OddDownloadClient(mode), [record], percent=100, seed=0, retries=0
    )
    assert len(report["mismatch"]) == 1
    actual = report["mismatch"][0]["reason"]
    assert actual == reason or actual.startswith(reason)


def test_verify_sample_expected_hash_without_name_is_reported():
    # A record with a hash but no file id cannot be re-downloaded at all.
    report = verify_sampled_upload(
        FakeDownloadClient({}),
        [{"file": "a.bin", "sha256": _sha(b"x")}],
        percent=100,
        seed=0,
    )
    assert report["mismatch"][0]["reason"] == "record has no file_id"
    # A record with a file id but neither recorded nor local hash has nothing to compare.
    report = verify_sampled_upload(
        FakeDownloadClient({}), [{"file_id": "id1"}], percent=100, seed=0
    )
    assert report["mismatch"][0]["reason"] == "no expected hash available"


def test_verify_sample_absolute_local_path_skips_source_root_join(tmp_path):
    local = tmp_path / "abs.bin"
    payload = b"absolute path bytes"
    local.write_bytes(payload)
    record = {"file": str(local), "file_id": "id7"}  # no recorded sha256
    client = FakeDownloadClient({"id7": payload})
    report = verify_sampled_upload(
        client, [record], percent=100, seed=0, source_root=str(tmp_path / "elsewhere")
    )
    assert report["ok"] == 1 and report["mismatch"] == []
