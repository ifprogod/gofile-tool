"""Read-only history index: journal discovery, both backends, limits, and failure paths."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from gofile_tool.cli.engine import run
from gofile_tool.errors import GofileError
from gofile_tool.jobs import history

SHA_A = "a" * 64
MD5_A = "b" * 32


def _sqlite_journal(directory: Path, rows: list[tuple[str, str, str, int, str, str]]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    db_path = directory / "state.sqlite3"
    connection = sqlite3.connect(db_path)
    connection.executescript(
        """
        CREATE TABLE files (
            path TEXT PRIMARY KEY,
            sha256 TEXT NOT NULL,
            md5 TEXT NOT NULL,
            size INTEGER NOT NULL,
            state TEXT NOT NULL,
            file_id TEXT
        );
        """
    )
    connection.executemany("INSERT INTO files VALUES (?, ?, ?, ?, ?, ?)", rows)
    connection.commit()
    connection.close()
    return db_path


def _json_journal(directory: Path, files: dict[str, object]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    snapshot = directory / "state.part.json"
    snapshot.write_text(json.dumps({"version": 1, "files": files, "directories": {}}))
    return snapshot


def test_sqlite_journal_matches_by_digest(tmp_path: Path) -> None:
    _sqlite_journal(
        tmp_path / "job",
        [
            ("a.bin", SHA_A, MD5_A, 100, "done", "REMOTE1"),
            ("b.bin", "c" * 64, "d" * 32, 7, "done", "X"),
        ],
    )
    data = history.lookup_uploads(tmp_path, sha256=SHA_A.upper())
    assert data["count"] == 1
    assert data["truncated"] is False
    match = data["matches"][0]
    assert match["backend"] == "sqlite"
    assert match["file_id"] == "REMOTE1"
    assert match["journal"] == str(tmp_path / "job")
    assert match["journal_mtime"].endswith("+00:00")


def test_json_journal_matches_by_size_and_md5(tmp_path: Path) -> None:
    _json_journal(
        tmp_path / "job",
        {"a.bin": {"sha256": SHA_A, "md5": MD5_A, "size": 100, "state": "done", "id": "REMOTE2"}},
    )
    by_size = history.lookup_uploads(tmp_path, size=100)
    assert by_size["count"] == 1
    assert by_size["matches"][0]["file_id"] == "REMOTE2"
    assert history.lookup_uploads(tmp_path, md5=MD5_A.upper())["count"] == 1
    assert history.lookup_uploads(tmp_path, size=101)["count"] == 0


def test_target_file_supplies_size_and_both_digests(tmp_path: Path) -> None:
    target = tmp_path / "payload.bin"
    target.write_bytes(b"payload")
    digests, size = history._digest(target)
    assert size == len(b"payload")
    _sqlite_journal(
        tmp_path / "job", [("payload.bin", digests["sha256"], digests["md5"], size, "done", "ID")]
    )
    data = history.lookup_uploads(tmp_path, target=target)
    assert data["query"]["source"] == str(target)
    assert data["count"] == 1
    assert data["matches"][0]["file_id"] == "ID"


def test_explicit_digest_flag_wins_over_the_target(tmp_path: Path) -> None:
    target = tmp_path / "payload.bin"
    target.write_bytes(b"payload")
    data = history.lookup_uploads(tmp_path, target=target, sha256=SHA_A)
    assert data["query"]["sha256"] == SHA_A
    assert data["query"]["md5"] is not None


def test_invalid_queries_are_usage_errors(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="64 hex"):
        history.lookup_uploads(tmp_path, sha256="abc")
    with pytest.raises(GofileError, match="32 hex"):
        history.lookup_uploads(tmp_path, md5="z" * 32)
    with pytest.raises(GofileError, match="negative"):
        history.lookup_uploads(tmp_path, size=-1)
    with pytest.raises(GofileError, match="at least one of"):
        history.lookup_uploads(tmp_path)
    with pytest.raises(GofileError, match="existing regular file"):
        history.lookup_uploads(tmp_path, target=tmp_path / "missing.bin")
    link = tmp_path / "link.bin"
    link.symlink_to(tmp_path)
    with pytest.raises(GofileError, match="existing regular file"):
        history.lookup_uploads(tmp_path, target=link)


def test_limits_must_be_positive(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="--limit"):
        history.lookup_uploads(tmp_path, size=1, limit=0)
    with pytest.raises(GofileError, match="--max-depth"):
        history.lookup_uploads(tmp_path, size=1, max_depth=0)


def test_root_must_be_a_real_directory(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="--root"):
        history.lookup_uploads(tmp_path / "missing", size=1)
    link = tmp_path / "link"
    link.symlink_to(tmp_path)
    with pytest.raises(GofileError, match="--root"):
        history.lookup_uploads(link, size=1)


def test_walk_reports_its_own_journals_and_skips_noise(tmp_path: Path) -> None:
    rows = [("a.bin", SHA_A, MD5_A, 1, "done", "ID")]
    _sqlite_journal(tmp_path / "job", rows)
    _sqlite_journal(tmp_path / "node_modules", rows)
    _sqlite_journal(tmp_path / "deep" / "b" / "c" / "d" / "e" / "f", rows)
    outside = _sqlite_journal(tmp_path.parent / "outside-journal", rows)
    (tmp_path / "linked-dir").symlink_to(outside.parent)
    (tmp_path / "linked-file").mkdir()
    (tmp_path / "linked-file" / "state.sqlite3").symlink_to(outside)

    default = history.lookup_uploads(tmp_path, size=1)
    assert [entry["journal"] for entry in default["matches"]] == [str(tmp_path / "job")]

    deeper = history.lookup_uploads(tmp_path, size=1, max_depth=6)
    assert {Path(entry["journal"]).name for entry in deeper["matches"]} == {"job", "f"}


def test_unreadable_journal_is_reported_not_raised(tmp_path: Path) -> None:
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "state.sqlite3").write_bytes(b"not a database")
    _sqlite_journal(tmp_path / "good", [("a.bin", SHA_A, MD5_A, 1, "done", "OK")])
    data = history.lookup_uploads(tmp_path, size=1)
    assert data["count"] == 1
    assert len(data["journals_skipped"]) == 1
    assert data["journals_skipped"][0]["journal"].endswith("state.sqlite3")


def test_corrupt_json_journal_is_reported_not_raised(tmp_path: Path) -> None:
    corrupt = tmp_path / "corrupt"
    corrupt.mkdir()
    (corrupt / "state.part.json").write_text("{not json")
    data = history.lookup_uploads(tmp_path, size=1)
    assert data["count"] == 0
    assert data["journals_skipped"][0]["reason"]


def test_json_journal_with_a_non_record_entry_is_reported_not_raised(tmp_path: Path) -> None:
    _json_journal(tmp_path / "job", {"a.bin": "not-a-record"})  # type: ignore[dict-item]
    data = history.lookup_uploads(tmp_path, size=1)
    assert data["count"] == 0
    assert "corrupt" in data["journals_skipped"][0]["reason"]


def test_json_journal_stops_at_the_limit(tmp_path: Path) -> None:
    _json_journal(
        tmp_path / "job",
        {
            "a.bin": {"sha256": SHA_A, "md5": MD5_A, "size": 1, "state": "done", "id": "1"},
            "b.bin": {"sha256": SHA_A, "md5": MD5_A, "size": 1, "state": "done", "id": "2"},
        },
    )
    data = history.lookup_uploads(tmp_path, size=1, limit=1)
    assert data["count"] == 1
    assert data["truncated"] is True


def test_json_journal_with_foreign_shape_is_reported_not_raised(tmp_path: Path) -> None:
    _json_journal(tmp_path / "list-files", ["not-a-record"])  # type: ignore[dict-item]
    _json_journal(tmp_path / "not-a-map", {})
    (tmp_path / "not-a-map" / "state.part.json").write_text(
        json.dumps({"version": 1, "files": [], "directories": {}})
    )
    data = history.lookup_uploads(tmp_path, size=1)
    assert data["count"] == 0
    assert len(data["journals_skipped"]) == 2
    assert all("corrupt" in entry["reason"] for entry in data["journals_skipped"])


def test_limit_stops_the_scan_and_marks_truncation(tmp_path: Path) -> None:
    _sqlite_journal(
        tmp_path / "job",
        [("a.bin", SHA_A, MD5_A, 1, "done", "1"), ("b.bin", SHA_A, MD5_A, 1, "done", "2")],
    )
    _sqlite_journal(tmp_path / "job2", [("c.bin", SHA_A, MD5_A, 1, "done", "3")])
    data = history.lookup_uploads(tmp_path, size=1, limit=1)
    assert data["count"] == 1
    assert data["truncated"] is True
    assert data["journals_scanned"] == 1


def test_readonly_open_falls_back_to_immutable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sqlite_journal(tmp_path / "job", [("a.bin", SHA_A, MD5_A, 1, "done", "1")])
    real_connect = sqlite3.connect
    calls: list[str] = []

    def fake_connect(database: str, **kwargs: object) -> sqlite3.Connection:
        calls.append(database)
        if len(calls) == 1:
            raise sqlite3.OperationalError("attempt to write a readonly database")
        return real_connect(database.replace("&immutable=1", ""), **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(history.sqlite3, "connect", fake_connect)
    data = history.lookup_uploads(tmp_path, size=1)
    assert data["count"] == 1
    assert calls[1].endswith("mode=ro&immutable=1")


def test_cli_history_end_to_end(tmp_path: Path) -> None:
    _sqlite_journal(tmp_path / "job", [("a.bin", SHA_A, MD5_A, 5, "done", "REMOTE")])
    envelope, code, _ = run(
        ["history", "--root", str(tmp_path), "--size", "5", "--json"],
    )
    assert code == 0 and envelope["ok"]
    data = envelope["data"]
    assert data["count"] == 1
    assert data["matches"][0]["file_id"] == "REMOTE"
    target_envelope, target_code, _ = run(
        ["history", str(tmp_path / "a.bin"), "--root", str(tmp_path), "--json"]
    )
    assert target_code == 2
    assert target_envelope["error"]["code"] == "INVALID_INPUT"


def test_journal_summary_counts_states_per_backend(tmp_path: Path) -> None:
    _sqlite_journal(
        tmp_path / "a",
        [("a.bin", SHA_A, MD5_A, 1, "done", "1"), ("b.bin", SHA_A, MD5_A, 2, "pending", None)],
    )
    _json_journal(
        tmp_path / "b",
        {"c.bin": {"sha256": SHA_A, "md5": MD5_A, "size": 3, "state": "done", "id": "3"}},
    )
    data = history.journal_summary(tmp_path)
    by_backend = {entry["backend"]: entry for entry in data["journals"]}
    assert by_backend["sqlite"]["file_count"] == 2
    assert by_backend["sqlite"]["states"] == {"done": 1, "pending": 1}
    assert by_backend["json"]["file_count"] == 1
    assert data["journals_skipped"] == []


def test_journal_summary_reports_broken_and_foreign_journals(tmp_path: Path) -> None:
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "state.sqlite3").write_bytes(b"not a database")
    _json_journal(tmp_path / "foreign", {"a.bin": "not-a-record"})  # type: ignore[dict-item]
    _json_journal(tmp_path / "listy", [])  # type: ignore[dict-item]
    (tmp_path / "listy" / "state.part.json").write_text(
        json.dumps({"version": 1, "files": [], "directories": {}})
    )
    data = history.journal_summary(tmp_path)
    assert data["journals"] == []
    assert len(data["journals_skipped"]) == 3


def test_journal_summary_validates_the_root(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="--root"):
        history.journal_summary(tmp_path / "missing")


def _journal_with_match(root: Path, file: Path) -> None:
    """Write one JSON-backend journal that records a completed upload for `file`."""
    payload = file.read_bytes()
    import hashlib

    directory = root / "job-export"
    directory.mkdir(parents=True)
    (directory / "journal.jsonl").write_text(
        json.dumps(
            {
                "event": "uploaded",
                "path": str(file),
                "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "md5": hashlib.md5(payload).hexdigest(),
                "content_id": "AbCdEf12",
            }
        )
        + "\n",
        encoding="utf-8",
    )


def test_history_export_writes_json_lines(tmp_path: Path) -> None:
    file = tmp_path / "payload.bin"
    file.write_bytes(b"abc")
    _journal_with_match(tmp_path, file)
    envelope, code, _ = run(
        [
            "history",
            "--root",
            str(tmp_path),
            "--size",
            "3",
            "--export",
            str(tmp_path / "out.jsonl"),
            "--json",
        ]
    )
    assert code == 0
    export = envelope["data"]["export"]
    lines = (tmp_path / "out.jsonl").read_text(encoding="utf-8").splitlines()
    assert export["lines"] == len(lines) == envelope["data"]["count"]
    for line in lines:
        assert json.loads(line)["size"] == 3
    assert export["bytes"] == (tmp_path / "out.jsonl").stat().st_size


def test_history_export_is_create_only(tmp_path: Path) -> None:
    existing = tmp_path / "out.jsonl"
    existing.write_text("{}\n", encoding="utf-8")
    envelope, code, _ = run(
        ["history", "--root", str(tmp_path), "--size", "3", "--export", str(existing), "--json"]
    )
    assert code == 2
    assert envelope["error"]["code"] == "COLLISION"
    assert existing.read_text(encoding="utf-8") == "{}\n"


def test_history_export_refuses_a_symlink_and_a_missing_directory(tmp_path: Path) -> None:
    real = tmp_path / "real.jsonl"
    real.write_text("", encoding="utf-8")
    link = tmp_path / "link.jsonl"
    link.symlink_to(real)
    envelope, code, _ = run(
        ["history", "--root", str(tmp_path), "--size", "3", "--export", str(link), "--json"]
    )
    assert code == 2
    assert envelope["error"]["code"] == "UNSAFE_PATH"

    envelope, code, _ = run(
        [
            "history",
            "--root",
            str(tmp_path),
            "--size",
            "3",
            "--export",
            str(tmp_path / "nope" / "out.jsonl"),
            "--json",
        ]
    )
    assert code == 3
    assert envelope["error"]["code"] == "NOT_FOUND"
