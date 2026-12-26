"""`gft version`, `gft env`, and `gft support-bundle` stay offline, bounded, and redacted."""

from __future__ import annotations

import hashlib
import json
from importlib.metadata import PackageNotFoundError
from pathlib import Path

import pytest

from gofile_tool import __version__
from gofile_tool.cli import engine, introspection
from gofile_tool.errors import GofileError


def test_version_report_describes_the_build() -> None:
    report = introspection.version_report()
    assert report["version"] == __version__
    assert report["entry_points"] == ["gft", "gofile-tool", "gf"]
    assert report["mcp_entry_point"] == "gft-mcp"
    assert set(report["extras"]) == {"quickjs", "crypto", "mcp"}
    assert all(isinstance(value, bool) for value in report["extras"].values())
    assert Path(report["package_path"]).name == "gofile_tool"


def test_version_report_falls_back_and_flags_stale_metadata(monkeypatch) -> None:
    monkeypatch.setattr(
        introspection,
        "distribution_version",
        lambda name: (_ for _ in ()).throw(PackageNotFoundError(name)),
    )
    assert introspection.version_report()["distribution_version"] == __version__
    assert introspection.version_report()["distribution_metadata_stale"] is False

    monkeypatch.setattr(introspection, "distribution_version", lambda name: "0.0.1")
    stale = introspection.version_report()
    assert stale["distribution_version"] == "0.0.1"
    assert stale["distribution_metadata_stale"] is True


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("http://proxy.internal:3128", "http://proxy.internal:3128"),
        ("proxy.internal", "http://proxy.internal"),
        ("http://user:secret@proxy.internal:8080", "http://proxy.internal:8080"),
        ("socks5://proxy.internal", "socks5://proxy.internal"),
        ("http:///nohost", "<unparsed>"),
    ],
)
def test_proxy_shape_never_echoes_credentials(raw, expected) -> None:
    assert introspection._proxy_shape(raw) == expected


def test_environment_report_names_sources_without_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GOFILE_TOKEN", "super-secret-token")
    monkeypatch.setenv("HTTPS_PROXY", "http://user:secret@proxy.internal:8080")
    monkeypatch.setenv("GFT_LANG", "vi")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    report = introspection.environment_report()
    rendered = json.dumps(report)
    assert "super-secret-token" not in rendered
    assert "secret" not in rendered
    assert report["token_source"] == "environment:GOFILE_TOKEN"
    assert report["language"] == "vi"
    assert report["proxy"] == "http://proxy.internal:8080"
    assert report["environment"]["GOFILE_TOKEN"] is True
    assert report["paths"]["profiles"]["path"].endswith("profiles.json")
    assert report["paths"]["cache_root"]["path"].endswith("blobs")


def test_environment_report_reads_the_gft_token_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    monkeypatch.setenv("GFT_TOKEN", "alias-token")
    policy = tmp_path / "config" / "gofile-tool" / "gft.policy.toml"
    policy.parent.mkdir(parents=True)
    policy.write_text("deny = []\n", encoding="utf-8")
    report = introspection.environment_report()
    assert report["token_source"] == "environment:GFT_TOKEN"
    assert report["xdg"]["config_home"] == str(tmp_path / "config")
    assert report["xdg"]["state_home"] == str(tmp_path / "state")
    assert report["paths"]["policy"] == {"path": str(policy), "exists": True}


def test_support_bundle_writes_redacted_documents(tmp_path: Path) -> None:
    destination = tmp_path / "bundle"
    manifest = introspection.support_bundle(str(destination))
    assert manifest["bundle"] == str(destination)
    assert sorted(manifest["contents"]) == ["environment.json", "version.json"]
    for entry in manifest["destinations"]:
        body = (destination / entry["file"]).read_bytes()
        assert hashlib.sha256(body).hexdigest() == entry["sha256"]
        assert entry["bytes"] == len(body)
    written = (destination / "manifest.json").read_bytes()
    assert hashlib.sha256(written).hexdigest() == manifest["manifest_sha256"]
    assert any("credential" in item for item in manifest["excluded"])


def test_support_bundle_refuses_unsafe_destinations(tmp_path: Path) -> None:
    with pytest.raises(GofileError) as missing:
        introspection.support_bundle("")
    assert missing.value.code == "INVALID_INPUT"

    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(GofileError) as symlinked:
        introspection.support_bundle(str(link))
    assert symlinked.value.code == "UNSAFE_PATH"

    file_path = tmp_path / "file.bin"
    file_path.write_bytes(b"x")
    with pytest.raises(GofileError) as collision:
        introspection.support_bundle(str(file_path))
    assert collision.value.code == "COLLISION"


@pytest.mark.parametrize(
    ("argv", "command"),
    [
        (["version", "--json"], "version"),
        (["env", "--json"], "env"),
    ],
)
def test_introspection_commands_return_envelopes(argv: list[str], command: str) -> None:
    envelope, code, _ = engine.run(argv)
    assert code == 0
    assert envelope["command"] == command
    assert envelope["ok"] is True
    assert envelope["data"]


def test_support_bundle_command_reports_its_manifest(tmp_path: Path) -> None:
    out = tmp_path / "support"
    envelope, code, _ = engine.run(["support-bundle", "-o", str(out), "--json"])
    assert code == 0
    assert envelope["command"] == "support-bundle"
    assert envelope["data"]["bundle"] == str(out)
    assert (out / "manifest.json").is_file()


def test_support_bundle_command_requires_a_destination() -> None:
    envelope, code, _ = engine.run(["support-bundle", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "-o DIR" in envelope["error"]["message"]


def test_introspection_commands_reject_unused_options() -> None:
    envelope, code, _ = engine.run(["env", "--recursive", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"


def _write_report(path: Path, *, language: str = "vi") -> Path:
    """Write an environment report shaped like `support-bundle` produces."""
    report = introspection.environment_report()
    report["language"] = language
    report["paths"]["policy"] = {"path": "/etc/policy.toml", "exists": True}
    path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return path


def test_environment_diff_reports_changed_added_and_removed(tmp_path: Path) -> None:
    previous = _write_report(tmp_path / "environment.json")
    diff = introspection.compare_environments(str(previous))
    assert diff["identical"] is False
    assert diff["changed"]["language"] == {"before": "vi", "after": "en"}
    assert diff["changed"]["paths.policy.exists"] == {"before": True, "after": False}
    assert diff["removed"] == {}


def test_environment_diff_of_an_identical_report(tmp_path: Path) -> None:
    path = tmp_path / "environment.json"
    path.write_text(
        json.dumps(introspection.environment_report(), indent=2, sort_keys=True), encoding="utf-8"
    )
    diff = introspection.compare_environments(str(path))
    assert diff["identical"] is True
    assert diff["differences"] == 0


def test_environment_diff_accepts_a_bundle_directory(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    introspection.support_bundle(str(bundle))
    diff = introspection.compare_environments(str(bundle))
    assert diff["compared_with"].endswith("environment.json")
    assert diff["identical"] is True


def test_environment_diff_rejects_unusable_inputs(tmp_path: Path) -> None:
    with pytest.raises(GofileError) as missing:
        introspection.compare_environments(str(tmp_path / "nope"))
    assert missing.value.code == "NOT_FOUND"

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(GofileError) as unparsable:
        introspection.compare_environments(str(broken))
    assert unparsable.value.code == "SCHEMA_ERROR"

    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps({"a": 1}), encoding="utf-8")
    with pytest.raises(GofileError) as shape:
        introspection.compare_environments(str(wrong))
    assert shape.value.code == "SCHEMA_ERROR"
    assert "environment.json" in str(shape.value)


def test_env_diff_command_reports_the_comparison(tmp_path: Path) -> None:
    previous = _write_report(tmp_path / "environment.json")
    envelope, code, _ = engine.run(["env", "--diff", str(previous), "--json"])
    assert code == 0
    assert envelope["data"]["diff"]["changed"]["language"]["before"] == "vi"


def test_diff_is_rejected_for_another_introspection_command() -> None:
    from argparse import Namespace

    with pytest.raises(GofileError) as wrong_command:
        introspection.run_introspection(Namespace(cmd="version", diff="x"))
    assert wrong_command.value.code == "INVALID_INPUT"
    assert "only available for `gft env`" in str(wrong_command.value)
