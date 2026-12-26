"""CLI surface guards: audit verify exit code, sign clobber, check and keygen help."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from gofile_tool.cli.command_handlers import run_sign_command
from gofile_tool.cli.command_help import (
    allowed_option_dests,
    command_help_text,
)
from gofile_tool.cli.engine import run
from gofile_tool.cli.option_policy import reject_unused_options
from gofile_tool.cli.parser import build_parser
from gofile_tool.controlplane import AuditLog
from gofile_tool.errors import GofileError
from gofile_tool.jobs import temp_downloads as td
from gofile_tool.jobs.journal import Journal
from gofile_tool.transfers.signing import generate_ed25519_keypair


def _write_audit_log(path: Path) -> None:
    log = AuditLog(path)
    log.append("alice", "run:backup", job="nightly")
    log.append("bob", "run:restore", job="nightly")


def test_completion_prints_a_sourceable_script_unless_json_is_requested(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from gofile_tool.cli.engine import main

    assert main(["completion", "bash"]) == 0
    script = capsys.readouterr().out
    assert script.startswith("complete -W '")

    assert main(["completion", "bash", "--json"]) == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is True
    assert envelope["data"]["script"].startswith("complete -W '")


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


def test_audit_verify_missing_log_fails_closed(tmp_path: Path) -> None:
    envelope, code, _ = run(["audit-verify", str(tmp_path / "missing.jsonl"), "--json"])
    assert code == 3
    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "NOT_FOUND"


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


def test_job_status_summary_counts_and_stays_command_specific(tmp_path: Path) -> None:
    job = tmp_path / "job"
    job.mkdir()
    with Journal(job) as journal:
        journal.write(
            {
                "version": 1,
                "binding": "b",
                "directories": {"": "root"},
                "files": {
                    "a.txt": {"sha256": "s", "md5": "m", "size": 1, "state": "done"},
                    "b.txt": {"sha256": "s", "md5": "m", "size": 2, "state": "pending"},
                },
                "inflight": None,
            }
        )
    envelope, code, _ = run(["job-status", "--job-dir", str(job), "--summary", "--json"])
    assert code == 0
    assert envelope["data"] == {
        "version": 1,
        "backend": "json",
        "summary": True,
        "binding": "b",
        "directory_count": 1,
        "file_count": 2,
        "states": {"done": 1, "pending": 1},
        "inflight": None,
    }
    full, full_code, _ = run(["job-status", "--job-dir", str(job), "--json"])
    assert full_code == 0 and sorted(full["data"]["files"]) == ["a.txt", "b.txt"]

    assert "--summary" in command_help_text("job-status")
    with pytest.raises(GofileError, match="not used by 'gft clean-locks'"):
        reject_unused_options(build_parser(), ["clean-locks", "--summary"], "clean-locks")


def test_sign_and_verify_sig_explain_non_manifest_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Binary or malformed input names the real problem instead of a codec error."""
    keypair = generate_ed25519_keypair()
    monkeypatch.setenv("GFT_AUDIT_SIGN_KEY", keypair["private_key"])
    binary = tmp_path / "blob.bin"
    binary.write_bytes(b"\xbc\x00\xff not text")
    broken = tmp_path / "broken.json"
    broken.write_text('{"pack_version": 2,,}', encoding="utf-8")
    scalar = tmp_path / "scalar.json"
    scalar.write_text("[1, 2, 3]", encoding="utf-8")

    for target in (binary,):
        with pytest.raises(GofileError) as not_text:
            run_sign_command(
                SimpleNamespace(
                    target=str(target), out=".", sign_key_env="GFT_AUDIT_SIGN_KEY", force=False
                )
            )
        assert not_text.value.code == "INVALID_INPUT"
        assert "UTF-8 JSON manifest" in str(not_text.value)
        assert "codec" not in str(not_text.value)

    with pytest.raises(GofileError) as malformed:
        run_sign_command(
            SimpleNamespace(
                target=str(broken), out=".", sign_key_env="GFT_AUDIT_SIGN_KEY", force=False
            )
        )
    assert malformed.value.code == "SCHEMA_ERROR"
    assert "not valid JSON" in str(malformed.value)

    with pytest.raises(GofileError) as not_object:
        run_sign_command(
            SimpleNamespace(
                target=str(scalar), out=".", sign_key_env="GFT_AUDIT_SIGN_KEY", force=False
            )
        )
    assert not_object.value.code == "SCHEMA_ERROR"
    assert "root must be a JSON object" in str(not_object.value)

    from gofile_tool.cli.command_handlers import run_verify_sig_command

    with pytest.raises(GofileError) as verify_binary:
        run_verify_sig_command(
            SimpleNamespace(target=str(binary), verify_pubkey=keypair["public_key"])
        )
    assert verify_binary.value.code == "INVALID_INPUT"
    assert "UTF-8 JSON manifest" in str(verify_binary.value)
