"""Unsigned artifact provenance must detect byte changes and reject unsafe paths."""

import json

import pytest

from tools.quality.release_provenance import build_manifest, verify_manifest


def test_provenance_round_trip_and_tamper(tmp_path):
    wheel = tmp_path / "fixture.whl"
    wheel.write_bytes(b"synthetic artifact")
    manifest = build_manifest(tmp_path, "a" * 40, "unit fixture")
    path = tmp_path / "PROVENANCE.json"
    path.write_text(json.dumps(manifest))
    verify_manifest(path, tmp_path)
    assert manifest["signed"] is False
    wheel.write_bytes(b"changed")
    with pytest.raises(ValueError, match="mismatch"):
        verify_manifest(path, tmp_path)


def test_provenance_rejects_invalid_commit(tmp_path):
    with pytest.raises(ValueError, match="commit"):
        build_manifest(tmp_path, "not-a-git-object", "unit fixture")


def test_provenance_rejects_path_escape(tmp_path):
    wheel = tmp_path / "fixture.whl"
    wheel.write_bytes(b"synthetic artifact")
    manifest = build_manifest(tmp_path, "a" * 40, "unit fixture")
    manifest["artifacts"]["../escape.whl"] = manifest["artifacts"].pop("fixture.whl")
    path = tmp_path / "PROVENANCE.json"
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="path"):
        verify_manifest(path, tmp_path)


def test_provenance_cli_never_overwrites(tmp_path):
    from tools.quality.release_provenance import main

    (tmp_path / "fixture.whl").write_bytes(b"synthetic artifact")
    output = tmp_path / "PROVENANCE.json"
    argv = ["--artifacts", str(tmp_path), "--commit", "a" * 40, "--output", str(output)]
    assert main(argv) == 0
    original = output.read_bytes()
    assert main(argv) == 1
    assert output.read_bytes() == original
    assert main(["--artifacts", str(tmp_path), "--verify", str(output)]) == 0


def test_provenance_does_not_claim_signature_verification(tmp_path):
    (tmp_path / "fixture.whl").write_bytes(b"synthetic artifact")
    manifest = build_manifest(tmp_path, "a" * 40, "unit fixture")
    manifest["signed"] = True
    output = tmp_path / "PROVENANCE.json"
    output.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="authenticate"):
        verify_manifest(output, tmp_path)
