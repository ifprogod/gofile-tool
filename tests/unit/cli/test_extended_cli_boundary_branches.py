"""Extended CLI boundaries: encrypt, sync, quota, job-reconcile, pack, archive, stream, batch."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from gofile_tool.cli import engine


def test_extended_cli_crypto_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:

    tok_f = tmp_path / "cli.token"
    tok_f.write_text("tok1\n", encoding="utf-8")
    os.chmod(tok_f, 0o600)
    pool_f = tmp_path / "cli.tokens"
    pool_f.write_text("tok1\ntok2\n", encoding="utf-8")
    os.chmod(pool_f, 0o600)

    # Crypto CLI errors & success:
    plain_in = tmp_path / "in.bin"
    plain_in.write_bytes(b"secret-data")
    assert engine.main(["encrypt", str(plain_in), "--json"]) == 2
    assert engine.main(["encrypt", str(plain_in), "-o", str(tmp_path / "o.enc"), "--json"]) == 2
    monkeypatch.setenv("GFT_TEST_KEY", "passphrase123")
    enc_out = tmp_path / "out.gftenc"
    dec_out = tmp_path / "out.plain"
    assert (
        engine.main(
            ["encrypt", str(plain_in), "-o", str(enc_out), "--key-env", "GFT_TEST_KEY", "--json"]
        )
        == 0
    )
    assert (
        engine.main(
            ["decrypt", str(enc_out), "-o", str(dec_out), "--key-env", "GFT_TEST_KEY", "--json"]
        )
        == 0
    )
    assert dec_out.read_bytes() == b"secret-data"


def test_extended_cli_sync_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sync_src = tmp_path / "sync_src"
    (sync_src / "newsub").mkdir(parents=True)
    (sync_src / "same.txt").write_bytes(b"same")
    (sync_src / "changed.txt").write_bytes(b"new-bytes")
    (sync_src / "newsub" / "added.txt").write_bytes(b"added")

    tok_f = tmp_path / "cli.token"
    tok_f.write_text("tok1\n", encoding="utf-8")
    os.chmod(tok_f, 0o600)
    pool_f = tmp_path / "cli.tokens"
    pool_f.write_text("tok1\ntok2\n", encoding="utf-8")
    os.chmod(pool_f, 0o600)

    # Sync CLI validation errors & dispatches:
    assert engine.main(["sync", str(sync_src), "--bidirectional", "--pull", "--json"]) == 2
    assert engine.main(["sync", str(sync_src), "--bidirectional", "--json"]) == 2
    assert engine.main(["sync", "code1", "--pull", "--mirror", "--json"]) == 2
    assert engine.main(["sync", str(sync_src), "--json"]) == 2
    assert engine.main(["sync", str(sync_src), "--folder-id", "f1", "--mirror", "--json"]) == 2

    monkeypatch.setattr(
        "gofile_tool.transfers.sync.sync_bidirectional",
        lambda *a, **k: {"direction": "bidirectional"},
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.sync.sync_pull", lambda *a, **k: {"direction": "pull"}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.sync.sync_push", lambda *a, **k: {"direction": "push"}
    )
    assert (
        engine.main(
            [
                "sync",
                str(sync_src),
                "--bidirectional",
                "--folder-id",
                "f1",
                "--token-file",
                str(tok_f),
                "--json",
            ]
        )
        == 0
    )
    assert engine.main(["sync", "code1", "--pull", "-o", str(tmp_path), "--json"]) == 0
    assert (
        engine.main(
            [
                "sync",
                str(sync_src),
                "--folder-id",
                "f1",
                "--mirror",
                "--yes",
                "--token-file",
                str(tok_f),
                "--json",
            ]
        )
        == 0
    )


def test_extended_cli_quota_and_job_reconcile_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:

    tok_f = tmp_path / "cli.token"
    tok_f.write_text("tok1\n", encoding="utf-8")
    os.chmod(tok_f, 0o600)
    pool_f = tmp_path / "cli.tokens"
    pool_f.write_text("tok1\ntok2\n", encoding="utf-8")
    os.chmod(pool_f, 0o600)

    # Quota CLI single + pool:
    monkeypatch.setattr("gofile_tool.api.quota.compute_quota", lambda c: {"account_id": "a1"})
    monkeypatch.setattr(
        "gofile_tool.api.quota.compute_pool_quota",
        lambda factory, toks: {"pool_size": len(toks), "probe": type(factory(toks[0])).__name__},
    )
    assert engine.main(["quota", "--token-file", str(tok_f), "--json"]) == 0
    assert engine.main(["quota", "--token-pool", str(pool_f), "--json"]) == 0

    # job-reconcile CLI:
    assert engine.main(["job-reconcile", "--token-file", str(tok_f), "--json"]) == 2
    monkeypatch.setattr(
        "gofile_tool.jobs.reconcile.reconcile_upload_job",
        lambda c, jd, apply=False: {"reconciled": True},
    )
    assert (
        engine.main(
            ["job-reconcile", "--job-dir", str(tmp_path), "--token-file", str(tok_f), "--json"]
        )
        == 0
    )


def test_extended_cli_pack_and_archive_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sync_src = tmp_path / "sync_src"
    (sync_src / "newsub").mkdir(parents=True)
    (sync_src / "same.txt").write_bytes(b"same")
    (sync_src / "changed.txt").write_bytes(b"new-bytes")
    (sync_src / "newsub" / "added.txt").write_bytes(b"added")

    tok_f = tmp_path / "cli.token"
    tok_f.write_text("tok1\n", encoding="utf-8")
    os.chmod(tok_f, 0o600)
    pool_f = tmp_path / "cli.tokens"
    pool_f.write_text("tok1\ntok2\n", encoding="utf-8")
    os.chmod(pool_f, 0o600)

    plain_in = tmp_path / "in.bin"
    plain_in.write_bytes(b"secret-data")
    monkeypatch.setenv("GFT_TEST_KEY", "passphrase123")

    monkeypatch.setattr("gofile_tool.transfers.pack.pack_upload", lambda *a, **k: {"ok": True})
    monkeypatch.setattr("gofile_tool.transfers.pack.pack_download", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.archive_upload", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.archive_download", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_upload", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_download", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr("gofile_tool.api.dedup.dedup_folder", lambda *a, **k: {"ok": True})
    monkeypatch.setattr("gofile_tool.api.dedup.clone_content", lambda *a, **k: {"ok": True})

    assert engine.main(["pack-upload", str(plain_in), "--token-file", str(tok_f), "--json"]) == 0
    assert engine.main(["pack-download", "code1", "-o", str(tmp_path), "--json"]) == 0
    # archive-upload guest missing export-token + unset --key-env + valid:
    assert engine.main(["archive-upload", str(sync_src), "--json"]) == 2
    assert (
        engine.main(
            [
                "archive-upload",
                str(sync_src),
                "--token-file",
                str(tok_f),
                "--key-env",
                "UNSET_ENV_X",
                "--json",
            ]
        )
        == 2
    )
    assert (
        engine.main(
            [
                "archive-upload",
                str(sync_src),
                "--token-file",
                str(tok_f),
                "--key-env",
                "GFT_TEST_KEY",
                "--json",
            ]
        )
        == 0
    )
    assert engine.main(["archive-download", "code1", "-o", str(tmp_path), "--json"]) == 0


def test_extended_cli_stream_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:

    tok_f = tmp_path / "cli.token"
    tok_f.write_text("tok1\n", encoding="utf-8")
    os.chmod(tok_f, 0o600)
    pool_f = tmp_path / "cli.tokens"
    pool_f.write_text("tok1\ntok2\n", encoding="utf-8")
    os.chmod(pool_f, 0o600)

    plain_in = tmp_path / "in.bin"
    plain_in.write_bytes(b"secret-data")

    monkeypatch.setattr("gofile_tool.transfers.pack.pack_upload", lambda *a, **k: {"ok": True})
    monkeypatch.setattr("gofile_tool.transfers.pack.pack_download", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.archive_upload", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.archive_download", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_upload", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_download", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr("gofile_tool.api.dedup.dedup_folder", lambda *a, **k: {"ok": True})
    monkeypatch.setattr("gofile_tool.api.dedup.clone_content", lambda *a, **k: {"ok": True})

    # stream-upload missing --name, guest missing --export-token, file target, and stdin target:
    assert engine.main(["stream-upload", "--token-file", str(tok_f), "--json"]) == 2
    assert engine.main(["stream-upload", "--name", "a.bin", "--json"]) == 2
    assert (
        engine.main(
            [
                "stream-upload",
                str(plain_in),
                "--name",
                "a.bin",
                "--token-file",
                str(tok_f),
                "--json",
            ]
        )
        == 0
    )
    assert (
        engine.main(["stream-upload", "-", "--name", "a.bin", "--token-file", str(tok_f), "--json"])
        == 0
    )

    # stream-download to explicit output file:
    sd_file = tmp_path / "sd_out.bin"
    assert engine.main(["stream-download", "code1", "-o", str(sd_file), "--json"]) == 0


def test_extended_cli_batch_dedup_clone_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:

    tok_f = tmp_path / "cli.token"
    tok_f.write_text("tok1\n", encoding="utf-8")
    os.chmod(tok_f, 0o600)
    pool_f = tmp_path / "cli.tokens"
    pool_f.write_text("tok1\ntok2\n", encoding="utf-8")
    os.chmod(pool_f, 0o600)

    monkeypatch.setattr("gofile_tool.transfers.pack.pack_upload", lambda *a, **k: {"ok": True})
    monkeypatch.setattr("gofile_tool.transfers.pack.pack_download", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.archive_upload", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.archive_download", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_upload", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_download", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr("gofile_tool.api.dedup.dedup_folder", lambda *a, **k: {"ok": True})
    monkeypatch.setattr("gofile_tool.api.dedup.clone_content", lambda *a, **k: {"ok": True})

    # batch with --segments 2:
    batch_list = tmp_path / "targets.txt"
    batch_list.write_text("code1\n", encoding="utf-8")
    monkeypatch.setattr(
        engine.runner,
        "Gofile",
        lambda **kw: SimpleNamespace(
            token="tok",
            warnings=[],
            download=lambda *a, **k: [{"file": "x", "ok": True}],
        ),
    )
    assert (
        engine.main(
            ["batch", str(batch_list), "-o", str(tmp_path / "bout"), "--segments", "2", "--json"]
        )
        == 0
    )

    # dedup & clone CLI:
    assert engine.main(["dedup", "fld1", "--token-file", str(tok_f), "--json"]) == 0
    assert engine.main(["clone", "code1", "--token-file", str(tok_f), "--json"]) == 2
    assert (
        engine.main(
            ["clone", "code1", "--destination", "fld1", "--token-file", str(tok_f), "--json"]
        )
        == 0
    )
    capsys.readouterr()
