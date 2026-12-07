"""Regression tests for the remaining low-severity audit findings.

R-07 audit-verify exit code, R-09 parity chunk auto-raise, S-06 sign -o collision,
U-02 check help bounds, U-03 queue --jobs validation, U-04 archive-extract target,
U-05 private visibility, U-07 keygen help, U-08 -V alias, U-10 non-tar archives.
"""

from __future__ import annotations

import io
import json
import os
import tarfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from gofile_tool.api.contents import ContentMixin
from gofile_tool.cli import commands as commands_mod
from gofile_tool.cli.command_help import (
    allowed_option_dests,
    command_help_text,
    semantic_option_dests,
)
from gofile_tool.cli.engine import run
from gofile_tool.cli.option_policy import reject_unused_options
from gofile_tool.cli.parser import build_parser
from gofile_tool.cli.v030_handlers import run_sign_command
from gofile_tool.controlplane import AuditLog
from gofile_tool.errors import GofileError
from gofile_tool.jobs import download_queue as dq
from gofile_tool.jobs import temp_downloads as td
from gofile_tool.transfers import pack
from gofile_tool.transfers.archive import SafeTarExtractor, archive_download, archive_extract_member
from gofile_tool.transfers.signing import generate_ed25519_keypair
from tests.unit.transfers.test_transfer_engines import (
    InMemoryGofileRepoClient,
    _pack_manifest_url,
    _read_manifest,
)

CONTENT_ID = "11111111-2222-3333-4444-555555555555"
MIB = 1024 * 1024


# ----------------------------------------------------------------------------- R-07


def _write_audit_log(path: Path) -> None:
    log = AuditLog(path)
    log.append("alice", "run:backup", job="nightly")
    log.append("bob", "run:restore", job="nightly")


def test_audit_verify_exits_nonzero_on_a_broken_chain(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    _write_audit_log(audit)

    envelope, code, _ = run(["audit-verify", str(audit), "--json"])
    assert code == 0
    assert envelope["ok"] is True
    assert envelope["data"]["ok"] is True
    assert envelope["data"]["records"] == 2

    lines = audit.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[1])
    tampered["action"] = "run:delete"
    lines[1] = json.dumps(tampered, sort_keys=True, separators=(",", ":"))
    audit.write_text("\n".join(lines) + "\n", encoding="utf-8")

    envelope, code, _ = run(["audit-verify", str(audit), "--json"])
    assert code == 5
    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "INTEGRITY_ERROR"
    assert "broken at record 1" in envelope["error"]["message"]
    assert "hash mismatch" in envelope["error"]["message"]


# ----------------------------------------------------------------------------- R-09


class _WarnPackClient(InMemoryGofileRepoClient):
    def __init__(self) -> None:
        super().__init__()
        self.warnings: list[str] = []


def test_parity_pack_raises_chunk_size_instead_of_failing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _WarnPackClient()
    src = tmp_path / "big.bin"
    src.write_bytes(os.urandom(5 * MIB + 123))
    monkeypatch.setattr(pack, "MAX_DATA_SHARDS", 2)

    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=MIB, parity_shards=1)
    assert up["ok"] is True
    assert up["part_count"] == 2
    assert up["chunk_size"] == 3 * MIB
    assert len(up["warnings"]) == 1
    assert "at most 2 data shards" in up["warnings"][0]
    assert client.warnings == up["warnings"]

    manifest = _read_manifest(client, _pack_manifest_url(client, str(up["pack_folder_id"])))
    assert manifest["chunk_size"] == 3 * MIB
    assert manifest["shard_unit"] == 3 * MIB
    assert [p["size"] for p in manifest["parts"]] == [3 * MIB, 2 * MIB + 123]

    # Exactly at the ceiling nothing is raised, and packs without parity are never touched.
    exact = tmp_path / "exact.bin"
    exact.write_bytes(os.urandom(2 * MIB))
    at_limit = pack.pack_upload(client, exact, folder_id="root1", chunk_size=MIB, parity_shards=1)
    assert at_limit["part_count"] == 2
    assert at_limit["chunk_size"] == MIB
    assert at_limit["warnings"] == []

    plain = pack.pack_upload(client, src, folder_id="root1", chunk_size=MIB, parity_shards=0)
    assert plain["part_count"] == 6
    assert plain["chunk_size"] == MIB
    assert plain["warnings"] == []


# ----------------------------------------------------------------------------- S-06


def test_sign_output_refuses_to_clobber_without_force(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    keypair = generate_ed25519_keypair()
    monkeypatch.setenv("GFT_AUDIT_SIGN_KEY", keypair["private_key"])
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"pack_version": 2, "parts": []}), encoding="utf-8")

    def sign(out: str, force: bool = False) -> dict[str, Any]:
        return run_sign_command(
            SimpleNamespace(
                target=str(manifest),
                out=out,
                sign_key_env="GFT_AUDIT_SIGN_KEY",
                force=force,
            )
        )

    # In-place signing stays the default.
    signed = sign(".")
    assert signed["path"] == str(manifest)
    assert "gft_signature" in json.loads(manifest.read_text(encoding="utf-8"))

    existing = tmp_path / "existing.json"
    existing.write_text("keep me", encoding="utf-8")
    with pytest.raises(GofileError) as collision:
        sign(str(existing))
    assert collision.value.code == "COLLISION"
    assert existing.read_text(encoding="utf-8") == "keep me"

    forced = sign(str(existing), force=True)
    assert forced["path"] == str(existing)
    assert "gft_signature" in json.loads(existing.read_text(encoding="utf-8"))

    fresh = sign(str(tmp_path / "fresh.json"))
    assert fresh["path"] == str(tmp_path / "fresh.json")
    assert (tmp_path / "fresh.json").exists()

    # `-o` pointing back at the input is still in-place signing.
    assert sign(str(manifest))["path"] == str(manifest)

    parser = build_parser()
    reject_unused_options(parser, ["sign", "m.json", "--sign-key-env", "E", "--force"], "sign")
    assert "--force" in command_help_text("sign")
    assert "force" in allowed_option_dests("sign")


# ----------------------------------------------------------------------------- U-02


def test_check_help_matches_the_enforced_bounds(tmp_path: Path) -> None:
    help_text = td._parser().format_help()
    assert f"1..{td.MAX_JOBS}" in help_text
    assert f"1..{td.MAX_WORKERS}" in help_text
    assert f"<={td.MAX_COMBINED_WORKERS}" in help_text
    assert "1..64" not in help_text
    assert "<=512" not in help_text

    def validate(*flags: str) -> None:
        args = td._parser().parse_args([str(tmp_path / "list.txt"), *flags])
        td._validate(args)

    validate("--jobs", str(td.MAX_JOBS), "--workers", "16")
    with pytest.raises(GofileError) as combined:
        validate("--jobs", str(td.MAX_JOBS), "--workers", "17")
    assert combined.value.code == "INVALID_INPUT"
    assert str(td.MAX_COMBINED_WORKERS) in str(combined.value)
    with pytest.raises(GofileError):
        validate("--jobs", "0")
    with pytest.raises(GofileError):
        validate("--workers", str(td.MAX_WORKERS + 1))


# ----------------------------------------------------------------------------- U-03


def test_queue_jobs_bound_is_shared_by_run_and_drain(tmp_path: Path, capsys: Any) -> None:
    def call(argv: list[str]) -> tuple[int, dict[str, Any]]:
        code = dq.main(argv)
        return code, json.loads(capsys.readouterr().out)

    code, payload = call(["drain", "--queue-dir", str(tmp_path), "--jobs", "129"])
    assert code == 2
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INVALID_INPUT"
    assert "drain jobs must be 1..128" in payload["error"]["message"]

    code, payload = call(["drain", "--queue-dir", str(tmp_path), "--jobs", "0"])
    assert code == 2
    assert "drain jobs must be 1..128" in payload["error"]["message"]

    code, payload = call(["run", "abc", "--queue-dir", str(tmp_path), "--jobs", "2"])
    assert code == 2
    assert payload["error"]["code"] == "INVALID_INPUT"
    assert "exactly one job" in payload["error"]["message"]

    # Non-execution actions never reach the validator.
    code, payload = call(["list", "--queue-dir", str(tmp_path), "--jobs", "0"])
    assert code == 0
    assert payload["data"] == []

    dq._validate_jobs(1)
    dq._validate_jobs(dq.MAX_DRAIN_JOBS)
    for bad in (0, -1, dq.MAX_DRAIN_JOBS + 1, True, 1.5, "4"):
        with pytest.raises(GofileError) as invalid:
            dq._validate_jobs(bad)  # type: ignore[arg-type]
        assert invalid.value.code == "INVALID_INPUT"

    with pytest.raises(GofileError):
        dq.DownloadQueue(tmp_path).drain(SimpleNamespace(token="t"), jobs=0)

    assert f"1..{dq.MAX_DRAIN_JOBS}" in dq.queue_parser().format_help()


# ----------------------------------------------------------------------------- U-04


def test_archive_extract_documents_and_reports_the_folder_target(tmp_path: Path) -> None:
    help_text = command_help_text("archive-extract")
    assert "FOLDER_ID" in help_text
    assert "CONTENT_ID" not in help_text
    assert "gft archive-extract FOLDER_ID --member src/main.py" in help_text

    class _NoIndex:
        token = "tok"
        deadline = 30.0

        def walk(self, code: str, *, password: Any, _end: float) -> list[dict[str, Any]]:
            return [{"id": "f1", "name": "payload.tar", "size": 3}]

    with pytest.raises(GofileError) as missing:
        archive_extract_member(_NoIndex(), CONTENT_ID, "src/main.py", tmp_path / "out")
    assert missing.value.code == "NOT_FOUND"
    assert "folder id" in str(missing.value)


# ----------------------------------------------------------------------------- U-05


class _Owner:
    token = "tok"
    deadline = 30.0

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, Any]] = []
        self.public_calls: list[tuple[Any, Any, Any, bool]] = []

    def require_owner(self) -> None:
        return None

    def request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        self.requests.append((method, path, kwargs.get("json")))
        return {"status": "ok"}

    def set_public(
        self,
        content_id: Any = None,
        code: Any = None,
        parent_id: Any = None,
        *,
        public: bool = True,
    ) -> bool:
        self.public_calls.append((content_id, code, parent_id, public))
        return public


def test_set_public_can_make_content_private_again() -> None:
    owner = _Owner()
    assert ContentMixin.set_public(owner, CONTENT_ID) is True
    assert ContentMixin.set_public(owner, CONTENT_ID, public=False) is False
    assert ContentMixin.set_public(owner, parent_id=CONTENT_ID, public=False) is False
    assert owner.requests == [
        (
            "PUT",
            f"/contents/{CONTENT_ID}/update",
            {"attribute": "public", "attributeValue": True, "recursive": True},
        ),
        (
            "PUT",
            f"/contents/{CONTENT_ID}/update",
            {"attribute": "public", "attributeValue": False, "recursive": True},
        ),
        (
            "PUT",
            f"/contents/{CONTENT_ID}/update",
            {"attribute": "public", "attributeValue": False, "recursive": True},
        ),
    ]
    with pytest.raises(GofileError) as bad:
        ContentMixin.set_public(owner, CONTENT_ID, public="false")  # type: ignore[arg-type]
    assert bad.value.code == "INVALID_INPUT"


def test_public_command_supports_private_and_is_allowed_by_the_policy() -> None:
    parser = build_parser()
    args = parser.parse_args(["public", CONTENT_ID, "--private"])
    assert args.private is True
    owner = _Owner()
    assert commands_mod.execute(owner, args, None, {}) == {"public": False}
    assert owner.public_calls == [(None, CONTENT_ID, None, False)]

    args = parser.parse_args(["public", CONTENT_ID])
    assert commands_mod.execute(owner, args, None, {}) == {"public": True}
    assert owner.public_calls[-1] == (None, CONTENT_ID, None, True)

    reject_unused_options(parser, ["public", CONTENT_ID, "--private"], "public")
    assert "private" in semantic_option_dests("public")
    assert "--private" in command_help_text("public")
    with pytest.raises(GofileError):
        reject_unused_options(parser, ["tree", CONTENT_ID, "--private"], "tree")


# ----------------------------------------------------------------------------- U-07 / U-08


def test_keygen_help_states_the_json_object_output_and_version_has_short_alias(
    capsys: Any,
) -> None:
    help_text = command_help_text("keygen")
    assert "JSON object" in help_text
    assert "not raw hex" in help_text
    assert "private_key" in help_text

    parser = build_parser()
    with pytest.raises(SystemExit) as short:
        parser.parse_args(["-V"])
    assert short.value.code == 0
    assert capsys.readouterr().out.startswith("gft ")
    with pytest.raises(SystemExit) as long:
        parser.parse_args(["--version"])
    assert long.value.code == 0


# ----------------------------------------------------------------------------- U-10


def _assert_integrity_error(path: Path, dest: Path) -> None:
    with pytest.raises(GofileError) as err:
        SafeTarExtractor.extract_all(path, dest)
    assert err.value.code == "INTEGRITY_ERROR"
    assert err.value.exit_code == 5
    assert "not a valid or complete tar file" in str(err.value)


def test_non_tar_and_truncated_archives_are_integrity_errors(tmp_path: Path) -> None:
    plain = tmp_path / "payload.bin"
    plain.write_bytes(b"this is definitely not a tar archive\n" * 64)
    _assert_integrity_error(plain, tmp_path / "out-plain")

    fake_gz = tmp_path / "broken.tar.gz"
    fake_gz.write_bytes(b"not gzip at all")
    _assert_integrity_error(fake_gz, tmp_path / "out-gz")

    fake_xz = tmp_path / "broken.tar.xz"
    fake_xz.write_bytes(b"not xz at all")
    _assert_integrity_error(fake_xz, tmp_path / "out-xz")

    fake_zst = tmp_path / "broken.tar.zst"
    fake_zst.write_bytes(b"not zstd at all")
    _assert_integrity_error(fake_zst, tmp_path / "out-zst")

    cut = tmp_path / "cut.tar"
    payload = b"x" * 4096
    with tarfile.open(cut, "w") as tf:
        info = tarfile.TarInfo("f.bin")
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
    cut.write_bytes(cut.read_bytes()[:1024])
    _assert_integrity_error(cut, tmp_path / "out-cut")

    # A complete archive still extracts normally.
    good = tmp_path / "good.tar"
    with tarfile.open(good, "w") as tf:
        info = tarfile.TarInfo("f.bin")
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
    assert SafeTarExtractor.extract_all(good, tmp_path / "out-good") == ["f.bin"]
    assert (tmp_path / "out-good" / "f.bin").read_bytes() == payload


def test_archive_download_of_a_non_tar_target_reports_integrity_error(tmp_path: Path) -> None:
    class _NonTarClient:
        def download(self, code: str, outdir: Any, **kwargs: Any) -> list[dict[str, Any]]:
            path = Path(outdir) / "payload.bin"
            path.write_bytes(b"remote payload that is not a tar archive\n" * 32)
            return [{"file": "payload.bin", "path": str(path), "ok": True}]

    outdir = tmp_path / "extracted"
    with pytest.raises(GofileError) as err:
        archive_download(_NonTarClient(), CONTENT_ID, outdir)
    assert err.value.code == "INTEGRITY_ERROR"
    assert "payload.bin" in str(err.value)
    assert list(outdir.iterdir()) == []


# ----------------------------------------------------------------------------- S-03 residual


def test_s3_gateway_auth_env_splits_access_key_and_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool.cli import v030_handlers as handlers

    captured: dict[str, Any] = {}

    class _Server:
        server_address = ("127.0.0.1", 1234)

        def serve_forever(self) -> None:
            return None

        def server_close(self) -> None:
            return None

    def factory(client: Any, target: str, **kwargs: Any) -> _Server:
        captured.update(kwargs)
        return _Server()

    monkeypatch.setattr("gofile_tool.gateways.create_s3_gateway", factory)

    def serve(secret: str) -> dict[str, Any]:
        monkeypatch.setenv("GFT_AUDIT_GW_AUTH", secret)
        return handlers.run_serve_command(
            object(),
            SimpleNamespace(
                protocol="s3",
                bind_host="127.0.0.1",
                port=0,
                target="root",
                gateway_auth_env="GFT_AUDIT_GW_AUTH",
                key_env=None,
                identity_key_env=None,
                bucket="b",
                serve_requests=0,
            ),
            None,
        )

    assert serve("AKIAEXAMPLE:super/secret+key")["protocol"] == "s3"
    assert captured["access_key"] == "AKIAEXAMPLE"
    assert captured["secret_key"] == "super/secret+key"

    serve("AKIAONLY")
    assert captured["access_key"] == "AKIAONLY"
    assert captured["secret_key"] is None
