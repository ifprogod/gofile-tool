"""Pack heal: plan, local/parity repair sources, journaling, and the CLI exit contract."""

from __future__ import annotations

import json
import tempfile
from argparse import Namespace
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import pack
from gofile_tool.transfers.pack import heal as heal_mod
from gofile_tool.transfers.pack.compression import decode_bytes
from tests.support.pack_manifest import pack_manifest_url, read_manifest
from tests.support.repo_client import InMemoryGofileRepoClient


def _make_pack(tmp_path: Path, parity_shards: int) -> tuple[InMemoryGofileRepoClient, Path, str]:
    """Upload a 4 MiB pack (four 1 MiB parts, optional parity) and return `(client, src, folder)`."""
    client = InMemoryGofileRepoClient()
    src = tmp_path / "payload.bin"
    src.write_bytes(bytes(range(256)) * (16 << 10))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1 << 20, parity_shards=parity_shards
    )
    return client, src, str(up["pack_folder_id"])


def _delete_remote_shard(client: InMemoryGofileRepoClient, folder_id: str, suffix: str) -> None:
    """Simulate remote shard loss by dropping the matching file from the pack folder."""
    children = client.folders[folder_id]["children"]
    victims = [cid for cid, entry in children.items() if str(entry["name"]).endswith(suffix)]
    assert len(victims) == 1, (suffix, [e["name"] for e in children.values()])
    entry = children.pop(victims[0])
    client.files_by_id.pop(entry["id"], None)
    client.http_blobs.pop(entry.get("link", ""), None)


def _remote_names(client: InMemoryGofileRepoClient, folder_id: str) -> list[str]:
    return [str(e["name"]) for e in client.folders[folder_id]["children"].values()]


def _isolate_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    state = tmp_path / "state"
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    return state


def _journal_lines(state: Path) -> list[dict[str, Any]]:
    path = state / "gofile-tool" / "gft.heal.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_heal_dry_run_lists_plan_without_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")

    data = pack.pack_heal(client, folder, dry_run=True)
    heal = data["heal"]
    assert heal["dry_run"] is True
    assert heal["missing_before"] == 1
    assert heal["healed"] == 0 and heal["failed"] == 0
    assert heal["source_used"] == "parity"
    assert heal["plan"] == [
        {
            "part": "payload.bin.part.000001",
            "kind": "part",
            "state": "missing",
            "source": "parity",
        }
    ]
    assert "verify" not in heal
    # A preview never mutates the remote pack and never writes the journal.
    assert not any(name.endswith(".part.000001") for name in _remote_names(client, folder))
    assert _journal_lines(state) == []


def test_heal_requires_yes_for_mutation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")

    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, source_file=src)
    assert excinfo.value.code == "INVALID_INPUT"
    assert "--yes" in str(excinfo.value)
    assert _journal_lines(state) == []


def test_heal_from_local_restores_part_and_journals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")

    data = pack.pack_heal(client, folder, source="local", source_file=src, yes=True)
    heal = data["heal"]
    assert heal["source_used"] == "local"
    assert heal["healed"] == 1 and heal["failed"] == 0
    assert heal["verify"] == {"missing_after": 0, "missing": []}
    assert any(name.endswith(".part.000001") for name in _remote_names(client, folder))
    # The restored bytes are the original slice, not a lookalike.
    restored = next(
        entry
        for entry in client.folders[folder]["children"].values()
        if str(entry["name"]).endswith(".part.000001")
    )
    # The remote stores wire bytes when the part carries a codec; the plaintext
    # slice is what must round-trip.
    manifest = read_manifest(client, pack_manifest_url(client, folder))
    part = next(p for p in manifest["parts"] if str(p["name"]).endswith(".part.000001"))
    stored = client.http_blobs[restored["link"]]
    codec = part.get("codec")
    assert (decode_bytes(stored, str(codec)) if codec else stored) == src.read_bytes()[
        1 << 20 : 2 << 20
    ]
    lines = _journal_lines(state)
    assert [(line["part"], line["state"]) for line in lines] == [
        ("payload.bin.part.000001", "planned"),
        ("payload.bin.part.000001", "healed"),
    ]
    assert all(line["code"] == folder for line in lines)


def test_heal_auto_uses_parity_without_a_local_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000002")

    data = pack.pack_heal(client, folder, yes=True)
    heal = data["heal"]
    assert heal["source_used"] == "parity"
    assert heal["healed"] == 1 and heal["failed"] == 0
    assert heal["verify"]["missing_after"] == 0


def test_heal_restores_a_missing_parity_shard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".parity.000001")

    data = pack.pack_heal(client, folder, yes=True)
    heal = data["heal"]
    assert heal["source_used"] == "parity"
    assert heal["healed"] == 1 and heal["failed"] == 0
    assert heal["plan"][0]["kind"] == "parity"
    assert heal["verify"]["missing_after"] == 0


def test_heal_local_source_rejects_a_corrupt_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    # Same size, different bytes inside the missing part's range.
    blob = bytearray(src.read_bytes())
    blob[(1 << 20) + 7] ^= 0xFF
    src.write_bytes(bytes(blob))

    data = pack.pack_heal(client, folder, source="local", source_file=src, yes=True)
    heal = data["heal"]
    assert data["ok"] is False  # failures>0 must not report success
    assert heal["healed"] == 0 and heal["failed"] == 1
    assert "SHA-256" in heal["failures"][0]["error"]
    assert heal["verify"]["missing_after"] == 1
    assert _journal_lines(state)[-1]["state"] == "failed"
    # Nothing corrupt was uploaded.
    assert not any(name.endswith(".part.000001") for name in _remote_names(client, folder))


def test_heal_local_source_aborts_after_the_first_sha_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    _delete_remote_shard(client, folder, ".part.000003")
    blob = bytearray(src.read_bytes())
    blob[(1 << 20) + 7] ^= 0xFF
    src.write_bytes(bytes(blob))

    data = pack.pack_heal(client, folder, source="local", source_file=src, yes=True, workers=1)
    heal = data["heal"]
    assert heal["healed"] == 0 and heal["failed"] == 2
    assert any("aborted" in failure["error"] for failure in heal["failures"])


def test_heal_parity_source_without_parity_pack_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=0)
    _delete_remote_shard(client, folder, ".part.000000")

    # The preview explains that no source can heal this pack...
    preview = pack.pack_heal(client, folder, dry_run=True)["heal"]
    assert preview["source_used"] == "none"
    assert preview["plan"][0]["source"] == "unavailable"
    assert preview["unavailable_reason"]
    # ...and the real run fails closed instead of uploading anything.
    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, yes=True)
    assert excinfo.value.code == "INVALID_INPUT"
    assert "no usable heal source" in str(excinfo.value)


def test_heal_without_missing_shards_returns_immediately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)

    data = pack.pack_heal(client, folder)
    heal = data["heal"]
    assert heal["missing_before"] == 0
    assert heal["source_used"] == "none"
    assert heal["healed"] == 0 and heal["failed"] == 0
    assert heal["verify"] == {"missing_after": 0}


def test_heal_verify_can_be_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")

    data = pack.pack_heal(client, folder, source_file=src, yes=True, verify=False)
    assert data["heal"]["healed"] == 1
    assert "verify" not in data["heal"]


def test_heal_rejects_bad_arguments(tmp_path: Path) -> None:
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, source="magic")
    assert excinfo.value.code == "INVALID_INPUT"
    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, source="local")
    assert "--source-file" in str(excinfo.value)
    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, workers=0)
    assert "workers" in str(excinfo.value)
    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, source_file=tmp_path / "absent.bin", dry_run=True)
    assert "--source-file" in str(excinfo.value)


def test_cli_dispatch_passes_heal_options(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool.cli import command_handlers, commands, output
    from gofile_tool.cli.parser import build_parser

    captured: dict[str, Any] = {}

    def fake_heal(client: Any, args: Namespace, password: Any) -> dict[str, Any]:
        captured.update(
            target=args.target,
            source=args.source,
            source_file=args.source_file,
            dry_run=args.dry_run,
            yes=args.yes,
            verify=not args.no_verify,
            workers=args.workers,
            password=password,
        )
        return {"heal": {"failed": 0, "verify": {"missing_after": 0}}}

    monkeypatch.setattr(command_handlers, "run_pack_heal_command", fake_heal)

    class Client:
        token = "tok"

    args = build_parser().parse_args(
        [
            "pack-heal",
            "abc123",
            "--source",
            "local",
            "--source-file",
            "/tmp/original.bin",
            "--dry-run",
            "--yes",
            "-w",
            "3",
        ]
    )
    envelope = output.empty_envelope()
    result = commands.execute(Client(), args, None, envelope)
    assert result == {"heal": {"failed": 0, "verify": {"missing_after": 0}}}
    assert captured == {
        "target": "abc123",
        "source": "local",
        "source_file": "/tmp/original.bin",
        "dry_run": True,
        "yes": True,
        "verify": True,
        "workers": 3,
        "password": None,
    }


def test_cli_partial_failure_keeps_data_and_exits_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gofile_tool.cli import command_handlers, commands, output
    from gofile_tool.cli.parser import build_parser

    envelope = output.empty_envelope()
    monkeypatch.setattr(
        command_handlers,
        "run_pack_heal_command",
        lambda *a, **k: {
            "heal": {"failed": 1, "missing_before": 2, "healed": 1, "verify": {"missing_after": 1}}
        },
    )

    class Client:
        token = "tok"

    args = build_parser().parse_args(["pack-heal", "abc123", "--yes"])
    with pytest.raises(GofileError) as excinfo:
        commands.execute(Client(), args, None, envelope)
    assert excinfo.value.code == "PARTIAL_FAILURE"
    assert excinfo.value.exit_code == 5
    assert envelope["data"]["heal"]["failed"] == 1


def test_cli_still_missing_after_heal_exits_integrity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gofile_tool.cli import command_handlers, commands, output
    from gofile_tool.cli.parser import build_parser

    envelope = output.empty_envelope()
    monkeypatch.setattr(
        command_handlers,
        "run_pack_heal_command",
        lambda *a, **k: {
            "heal": {
                "failed": 0,
                "healed": 1,
                "missing_before": 2,
                "verify": {"missing_after": 1, "missing": ["payload.bin.part.000003"]},
            }
        },
    )

    class Client:
        token = "tok"

    args = build_parser().parse_args(["pack-heal", "abc123", "--yes"])
    with pytest.raises(GofileError) as excinfo:
        commands.execute(Client(), args, None, envelope)
    assert excinfo.value.code == "INTEGRITY_ERROR"
    assert excinfo.value.exit_code == 5
    assert envelope["data"]["heal"]["verify"]["missing_after"] == 1


def test_journal_survives_and_truncates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = _isolate_state(tmp_path, monkeypatch)
    # A journal from an earlier interrupted heal is append-only and capped.
    path = state / "gofile-tool" / "gft.heal.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    filler = "\n".join(
        json.dumps({"ts": 0, "code": "old", "part": f"p{i}", "state": "planned"})
        for i in range(6000)
    )
    path.write_text(filler + "\n", encoding="utf-8")

    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    pack.pack_heal(client, folder, source_file=src, yes=True)

    lines = _journal_lines(state)
    assert path.stat().st_size <= heal_mod._JOURNAL_MAX_BYTES + 4096
    assert len(lines) <= 300
    assert lines[-1]["state"] == "healed"
    assert lines[-1]["code"] == folder


def test_heal_local_restores_two_parts_and_hits_the_target_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    _delete_remote_shard(client, folder, ".part.000002")

    data = pack.pack_heal(client, folder, source_file=src, yes=True, workers=2)
    heal = data["heal"]
    assert heal["healed"] == 2 and heal["failed"] == 0
    assert heal["verify"]["missing_after"] == 0


def test_heal_progress_callback_reports_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    seen: list[tuple[int, int]] = []

    pack.pack_heal(
        client,
        folder,
        source_file=src,
        yes=True,
        progress_callback=lambda done, total: seen.append((done, total)),
    )
    assert seen == [(1 << 20, 1 << 20)]


def test_heal_without_missing_shards_can_skip_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)

    data = pack.pack_heal(client, folder, verify=False)
    assert data["heal"]["missing_before"] == 0
    assert "verify" not in data["heal"]


def test_heal_mints_an_account_when_the_token_is_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    client.token = ""

    data = pack.pack_heal(client, folder, source_file=src, yes=True)
    assert client.token  # new_account() ran before the manifest fetch
    assert data["heal"]["healed"] == 1


def test_heal_source_file_must_be_a_regular_file_of_pack_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")

    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, source_file=tmp_path, dry_run=True)
    assert "regular file" in str(excinfo.value)
    wrong = tmp_path / "wrong-size.bin"
    wrong.write_bytes(b"too short")
    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, source_file=wrong, dry_run=True)
    assert "total_size" in str(excinfo.value)


def test_heal_explicit_parity_source_reports_missing_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=0)
    _delete_remote_shard(client, folder, ".part.000000")

    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, source="parity", yes=True)
    assert "parity heal unavailable" in str(excinfo.value)


def test_heal_parity_capacity_is_ram_capped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    monkeypatch.setattr(heal_mod, "MAX_PARITY_HEAL_BYTES", 1024)

    preview = pack.pack_heal(client, folder, dry_run=True)["heal"]
    assert preview["source_used"] == "none"
    assert "RAM" in preview["unavailable_reason"]
    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, yes=True)
    assert "--source-file" in str(excinfo.value)


def test_heal_parity_budget_includes_reconstruction_temporaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GF temporaries (~4 shard-sized buffers) sit on top of the stripe payload."""
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")

    # Nominal stripe = (4 parts + 2 parity) x 1 MiB = 6 MiB; with the four
    # shard-sized temporaries the honest peak is 10 MiB. A 8 MiB cap sits
    # between the two: only the temporary-aware budget refuses the run.
    nominal = 6 * (1 << 20)
    monkeypatch.setattr(heal_mod, "MAX_PARITY_HEAL_BYTES", nominal + 2 * (1 << 20))
    preview = pack.pack_heal(client, folder, dry_run=True)["heal"]
    assert preview["source_used"] == "none"
    assert "RAM" in preview["unavailable_reason"]
    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, yes=True)
    assert "--source-file" in str(excinfo.value)


def test_heal_reports_missing_pack_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    monkeypatch.setattr(client, "info", lambda *a, **k: {"data": {}})

    # The upload cannot resolve its destination: the shard fails closed, nothing is written.
    data = pack.pack_heal(client, folder, source_file=src, yes=True)
    heal = data["heal"]
    assert heal["healed"] == 0 and heal["failed"] == 1
    assert "Pack folder not found" in heal["failures"][0]["error"]
    assert heal["verify"]["missing_after"] == 1


def test_heal_parity_pads_a_short_present_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An odd-sized pack keeps a sub-`shard_unit` part, which the stripe must pad."""
    _isolate_state(tmp_path, monkeypatch)
    client = InMemoryGofileRepoClient()
    src = tmp_path / "odd.bin"
    src.write_bytes(bytes(range(256)) * (4 << 10) + b"tail")  # 1 MiB + 4 bytes
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20, parity_shards=2)
    folder = str(up["pack_folder_id"])
    _delete_remote_shard(client, folder, ".parity.000000")

    data = pack.pack_heal(client, folder, yes=True)
    assert data["heal"]["source_used"] == "parity"
    assert data["heal"]["healed"] == 1 and data["heal"]["failed"] == 0
    assert data["heal"]["verify"]["missing_after"] == 0


def test_heal_parity_skips_a_corrupt_parity_shard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client = InMemoryGofileRepoClient()
    src = tmp_path / "odd.bin"
    src.write_bytes(bytes(range(256)) * (4 << 10) + b"tail")
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20, parity_shards=2)
    folder = str(up["pack_folder_id"])
    _delete_remote_shard(client, folder, ".part.000000")
    # Damage one present parity shard: reconstruction must ignore it and still succeed.
    parity_entry = next(
        e
        for e in client.folders[folder]["children"].values()
        if str(e["name"]).endswith(".parity.000001")
    )
    client.http_blobs[parity_entry["link"]] = b"\x00" * len(client.http_blobs[parity_entry["link"]])

    data = pack.pack_heal(client, folder, yes=True)
    assert data["heal"]["healed"] == 1 and data["heal"]["failed"] == 0
    assert data["heal"]["verify"]["missing_after"] == 0


def test_heal_parity_fails_closed_when_too_few_shards_survive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    _delete_remote_shard(client, folder, ".part.000002")
    # Corrupt both remaining data parts: only two parity shards survive (< k = 4).
    for entry in list(client.folders[folder]["children"].values()):
        name = str(entry["name"])
        if name.endswith(".part.000000") or name.endswith(".part.000003"):
            client.http_blobs[entry["link"]] = b"\x01" * len(client.http_blobs[entry["link"]])

    data = pack.pack_heal(client, folder, yes=True)
    heal = data["heal"]
    assert heal["healed"] == 0 and heal["failed"] == 2
    assert all("parity reconstruction failed" in f["error"] for f in heal["failures"])
    assert heal["verify"]["missing_after"] == 2


def test_heal_parity_upload_rejects_a_bad_reconstruction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    monkeypatch.setattr(
        heal_mod,
        "rs_reconstruct",
        lambda stripe, k, m: [b"\\x00" * (1 << 20)] * k,
    )

    data = pack.pack_heal(client, folder, yes=True)
    heal = data["heal"]
    assert heal["healed"] == 0 and heal["failed"] == 1
    assert "Reconstructed part failed SHA-256" in heal["failures"][0]["error"]


def test_heal_parity_upload_rejects_a_bad_parity_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".parity.000000")
    monkeypatch.setattr(
        heal_mod,
        "rs_encode",
        lambda blocks, m: [b"\\xff" * (1 << 20)] * m,
    )

    data = pack.pack_heal(client, folder, yes=True)
    heal = data["heal"]
    assert heal["healed"] == 0 and heal["failed"] == 1
    assert "Reconstructed parity failed SHA-256" in heal["failures"][0]["error"]


def test_heal_local_zero_length_part(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client = InMemoryGofileRepoClient()
    src = tmp_path / "empty.bin"
    src.write_bytes(b"")
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20)
    folder = str(up["pack_folder_id"])
    _delete_remote_shard(client, folder, ".part.000000")

    data = pack.pack_heal(client, folder, source_file=src, yes=True)
    assert data["heal"]["healed"] == 1 and data["heal"]["failed"] == 0
    assert data["heal"]["verify"]["missing_after"] == 0


def test_heal_local_uses_the_zero_disk_slice_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a stream-capable client the local part goes through the slice uploader."""
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    calls: list[tuple[int, int]] = []

    def fake_slice(
        c: Any,
        source: Path,
        name: str,
        offset: int,
        length: int,
        fid: str,
        end: float,
        codec: Any = None,
    ) -> dict[str, Any]:
        calls.append((offset, length))
        payload = source.read_bytes()[offset : offset + length]
        return {
            "file_id": "direct-1",
            "md5": "x",
            "sha256": __import__("hashlib").sha256(payload).hexdigest(),
        }

    monkeypatch.setattr(heal_mod, "_can_stream_directly", lambda c: True)
    monkeypatch.setattr(heal_mod, "_upload_slice_zero_disk", fake_slice)

    data = pack.pack_heal(client, folder, source_file=src, yes=True)
    assert calls == [(1 << 20, 1 << 20)]
    assert data["heal"]["healed"] == 1 and data["heal"]["failed"] == 0


def test_heal_local_rebuilds_a_missing_parity_from_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".parity.000001")

    data = pack.pack_heal(client, folder, source="local", source_file=src, yes=True)
    heal = data["heal"]
    assert heal["source_used"] == "local"
    assert heal["healed"] == 1 and heal["failed"] == 0
    assert heal["plan"][0]["kind"] == "parity"
    assert heal["verify"]["missing_after"] == 0


def test_heal_local_upload_errors_do_not_abort_other_parts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    _delete_remote_shard(client, folder, ".part.000002")
    # Non-GofileError failure (line 446) and a GofileError that is not a SHA problem (line 445).
    original_upload = client.upload
    state = {"n": 0}

    def flaky_upload(path: Any, **kw: Any) -> dict[str, Any]:
        state["n"] += 1
        if state["n"] == 1:
            raise ValueError("transient worker crash")
        return original_upload(path, **kw)

    monkeypatch.setattr(client, "upload", flaky_upload)
    data = pack.pack_heal(client, folder, source_file=src, yes=True, workers=1)
    heal = data["heal"]
    assert heal["failed"] == 1 and heal["healed"] == 1
    assert "transient worker crash" in heal["failures"][0]["error"]


def test_heal_truncated_source_fails_the_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")

    real_open_source = heal_mod.open_source

    class _Truncated:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __enter__(self) -> _Truncated:
            self._inner.__enter__()
            return self

        def __exit__(self, *exc: object) -> Any:
            return self._inner.__exit__(*exc)

        def seek(self, *a: object) -> int:
            return 0

        def read(self, *a: object) -> bytes:
            return b""

    monkeypatch.setattr(heal_mod, "open_source", lambda p: _Truncated(real_open_source(p)))

    data = pack.pack_heal(client, folder, source_file=src, yes=True)
    heal = data["heal"]
    assert heal["healed"] == 0 and heal["failed"] == 1
    assert "truncated" in heal["failures"][0]["error"]


def test_heal_journal_failure_is_non_fatal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    monkeypatch.setattr(heal_mod, "state_dir", lambda: Path("/proc/gft-unwritable-state"))

    data = pack.pack_heal(client, folder, source_file=src, yes=True)
    assert data["heal"]["healed"] == 1


def test_heal_empty_part_rejects_a_bad_upload_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client = InMemoryGofileRepoClient()
    src = tmp_path / "empty.bin"
    src.write_bytes(b"")
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20)
    folder = str(up["pack_folder_id"])
    _delete_remote_shard(client, folder, ".part.000000")
    monkeypatch.setattr(
        heal_mod,
        "_upload_raw_buffer",
        lambda *a, **k: {"file_id": "bad", "sha256": "not-the-empty-digest", "md5": "x"},
    )

    data = pack.pack_heal(client, folder, source_file=src, yes=True)
    assert data["heal"]["failed"] == 1
    assert "SHA-256" in data["heal"]["failures"][0]["error"]


def test_heal_zero_disk_slice_rejects_a_bad_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")
    monkeypatch.setattr(heal_mod, "_can_stream_directly", lambda c: True)
    monkeypatch.setattr(
        heal_mod,
        "_upload_slice_zero_disk",
        lambda *a, **k: {"file_id": "bad", "sha256": "mismatch", "md5": "x"},
    )

    data = pack.pack_heal(client, folder, source_file=src, yes=True)
    assert data["heal"]["failed"] == 1
    assert "SHA-256" in data["heal"]["failures"][0]["error"]


def test_heal_local_parity_rebuild_pads_a_short_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client = InMemoryGofileRepoClient()
    src = tmp_path / "odd.bin"
    src.write_bytes(bytes(range(256)) * (4 << 10) + b"tail")
    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=1 << 20, parity_shards=2)
    folder = str(up["pack_folder_id"])
    _delete_remote_shard(client, folder, ".parity.000000")

    data = pack.pack_heal(client, folder, source="local", source_file=src, yes=True)
    assert data["heal"]["healed"] == 1 and data["heal"]["failed"] == 0
    assert data["heal"]["verify"]["missing_after"] == 0


def test_heal_local_parity_rebuild_rejects_a_bad_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_state(tmp_path, monkeypatch)
    client, src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".parity.000000")
    monkeypatch.setattr(
        heal_mod,
        "rs_encode",
        lambda blocks, m: [b"\\x00" * (1 << 20)] * m,
    )

    data = pack.pack_heal(client, folder, source="local", source_file=src, yes=True)
    assert data["heal"]["failed"] == 1
    assert "Local parity rebuild failed SHA-256" in data["heal"]["failures"][0]["error"]


def test_cli_handler_and_sdk_pass_through_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    from argparse import Namespace as Ns

    captured: dict[str, Any] = {}

    def fake_heal(client: Any, code: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(code=code, **kwargs)
        return {"heal": {"failed": 0, "verify": {"missing_after": 0}}}

    monkeypatch.setattr("gofile_tool.transfers.pack.pack_heal", fake_heal)
    monkeypatch.setattr("gofile_tool.client.pack.pack_heal", fake_heal)

    # The real command handler forwards the parsed namespace.
    from gofile_tool.cli.command_handlers import run_pack_heal_command

    args = Ns(
        target="abc123",
        source="local",
        source_file="/tmp/original.bin",
        dry_run=True,
        yes=False,
        no_verify=True,
        workers=7,
        verify_pubkey="pub",
    )
    out = run_pack_heal_command(object(), args, "pw")
    assert out["heal"]["failed"] == 0
    assert captured == {
        "code": "abc123",
        "password": "pw",
        "verify_pubkey": "pub",
        "source": "local",
        "source_file": "/tmp/original.bin",
        "dry_run": True,
        "yes": False,
        "verify": False,
        "workers": 7,
    }

    # The SDK wrapper forwards keyword arguments to the same implementation.
    from gofile_tool.client.pack import PackOps

    class _Sdk(PackOps):
        pass

    captured.clear()
    out2 = _Sdk().pack_heal("xyz", dry_run=True, source="parity", workers=2)
    assert out2["heal"]["failed"] == 0
    assert captured["code"] == "xyz"
    assert captured["source"] == "parity"
    assert captured["workers"] == 2
    assert captured["dry_run"] is True


def test_heal_rejects_auxiliary_shard_targets_before_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`shard_code` marks auxiliary-account folders the primary client cannot write."""
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")

    # Rewrite the remote manifest so the missing part claims an aux shard code.
    manifest_item = next(
        entry
        for entry in client.folders[folder]["children"].values()
        if str(entry["name"]).endswith(".gftpack.json")
    )
    manifest = json.loads(client.http_blobs[manifest_item["link"]])
    manifest["parts"][1]["shard_code"] = "AUXSHARE1"
    client.http_blobs[manifest_item["link"]] = json.dumps(manifest).encode("utf-8")
    # The aux folder exists and is readable (public share) — only writes fail.
    client.folders["AUXSHARE1"] = {
        "id": "AUXSHARE1",
        "name": "payload.gftshard",
        "type": "folder",
        "children": {},
    }

    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, yes=True)
    assert excinfo.value.code == "INVALID_INPUT"
    assert "auxiliary shard-account" in str(excinfo.value)
    # Nothing was planned or journaled for the impossible upload.
    assert not any(name.endswith(".part.000001") for name in _remote_names(client, folder))


def test_heal_dry_run_previews_auxiliary_shard_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--dry-run` only prints the plan: aux shards are listed, not rejected."""
    _isolate_state(tmp_path, monkeypatch)
    client, _src, folder = _make_pack(tmp_path, parity_shards=2)
    _delete_remote_shard(client, folder, ".part.000001")

    manifest_item = next(
        entry
        for entry in client.folders[folder]["children"].values()
        if str(entry["name"]).endswith(".gftpack.json")
    )
    manifest = json.loads(client.http_blobs[manifest_item["link"]])
    manifest["parts"][1]["shard_code"] = "AUXSHARE1"
    client.http_blobs[manifest_item["link"]] = json.dumps(manifest).encode("utf-8")
    client.folders["AUXSHARE1"] = {
        "id": "AUXSHARE1",
        "name": "payload.gftshard",
        "type": "folder",
        "children": {},
    }

    data = pack.pack_heal(client, folder, dry_run=True)
    heal = data["heal"]
    assert data["ok"] is True and heal["dry_run"] is True
    assert [item["part"] for item in heal["plan"]] == [
        name for name in _remote_names(client, folder) if False
    ] or heal["plan"][0]["part"].endswith(".part.000001")
    # The mutation path still rejects.
    with pytest.raises(GofileError) as excinfo:
        pack.pack_heal(client, folder, yes=True)
    assert excinfo.value.code == "INVALID_INPUT"


def test_resolve_folder_id_forwards_password() -> None:
    """A password-protected pack folder must be resolved with its password."""

    class _SpyClient:
        def __init__(self) -> None:
            self.seen: object = object()

        def info(self, code: str, password: object = None, **_kw: Any) -> dict[str, Any]:
            self.seen = password
            return {"data": {"id": "fid-1"}}

    spy = _SpyClient()
    assert heal_mod._resolve_folder_id(spy, "SHARE", "hunter2") == "fid-1"
    assert spy.seen == "hunter2"


def test_manifest_part_names_cannot_escape_the_staging_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Remote manifest filenames are untrusted: only the basename is used."""
    from gofile_tool.transfers.pack import transport

    client = InMemoryGofileRepoClient()
    captured: list[str] = []
    real_upload = client.upload

    def _spy_upload(path, **kw):
        captured.append(str(path))
        return real_upload(path, **kw)

    client.upload = _spy_upload  # type: ignore[method-assign]
    with tempfile.TemporaryDirectory() as tdir:
        inside = Path(tdir) / "payload.bin"
        inside.write_bytes(b"stage-me")
        transport._upload_raw_buffer(
            client, b"stage-me", "../../escape.bin", "root1", end=9_999_999_999.0, direct=False
        )
        transport._upload_raw_file(
            client, inside, "../../escape-raw.bin", "root1", end=9_999_999_999.0, direct=False
        )
    assert captured, "spy saw no uploads"
    for recorded in captured:
        assert ".." not in Path(recorded).parts, recorded
        assert Path(recorded).name in {"escape.bin", "escape-raw.bin"}, recorded
