"""Read-only dashboard endpoints: journal summary and the history lookup."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from gofile_tool.webui import create_app

TOKEN = "S3cret-WebUI-Token-0123456789-abcdefXYZ"


def _journal(root: Path, rows: list[tuple[str, str, int, str, str]]) -> None:
    import sqlite3

    (root / "job").mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(root / "job" / "state.sqlite3")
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
    connection.executemany(
        "INSERT INTO files VALUES (?, ?, ?, ?, ?, ?)",
        [(path, sha, "b" * 32, size, state, file_id) for path, sha, size, state, file_id in rows],
    )
    connection.commit()
    connection.close()


def _get(port: int, path: str, *, authorized: bool = True) -> tuple[int, dict]:
    headers = {"X-GFT-Token": TOKEN} if authorized else {}
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers)
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


@pytest.fixture()
def dashboard(tmp_path: Path):
    (tmp_path / "plain").mkdir()
    (tmp_path / "plain" / "state.part.json").write_text(
        json.dumps(
            {
                "version": 1,
                "files": {
                    "a.bin": {"sha256": "c" * 64, "md5": "d" * 32, "size": 7, "state": "done"}
                },
                "directories": {},
            }
        )
    )
    _journal(tmp_path, [("b.bin", "a" * 64, 7, "done", "REMOTE")])
    server = create_app(token=TOKEN, journal_root=str(tmp_path))
    server.port = 0
    server.start()
    try:
        yield server.port
    finally:
        server.stop()


def test_jobs_endpoint_summarizes_both_backends(dashboard: int) -> None:
    status, payload = _get(dashboard, "/api/jobs")
    assert status == 200 and payload["ok"]
    data = payload["data"]
    assert data["root"]
    backends = {entry["backend"] for entry in data["journals"]}
    assert backends == {"json", "sqlite"}
    assert all(entry["file_count"] == 1 for entry in data["journals"])
    assert all(entry["states"] == {"done": 1} for entry in data["journals"])


def test_history_endpoint_answers_and_validates(dashboard: int) -> None:
    status, payload = _get(dashboard, f"/api/history?sha256={'a' * 64}")
    assert status == 200 and payload["ok"]
    assert payload["data"]["count"] == 1
    assert payload["data"]["matches"][0]["file_id"] == "REMOTE"

    status, payload = _get(dashboard, "/api/history?size=abc")
    assert status == 400
    assert payload["error"]["code"] == "INVALID_INPUT"

    status, payload = _get(dashboard, "/api/history")
    assert status == 400 and "size, sha256, or md5" in payload["error"]["message"]

    status, payload = _get(dashboard, "/api/history?size=7&md5=&sha256=")
    assert status == 200
    assert payload["data"]["count"] == 2


def test_dashboard_endpoints_require_the_token(dashboard: int) -> None:
    for path in ("/api/jobs", "/api/history?size=1"):
        status, payload = _get(dashboard, path, authorized=False)
        assert status == 401
        assert payload["error"] == "AUTH_REQUIRED"


def test_shell_is_public_and_names_both_panels(dashboard: int) -> None:
    with urllib.request.urlopen(f"http://127.0.0.1:{dashboard}/") as response:
        body = response.read().decode()
    assert response.status == 200
    assert "Job journals" in body and "Upload history lookup" in body
