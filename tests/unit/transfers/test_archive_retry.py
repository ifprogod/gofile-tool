"""Archive member extraction retries transient store errors."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from gofile_tool import Gofile
from gofile_tool.transfers import archive
from tests.support.http import Response


def test_archive_extract_member_retries_transient_store_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:

    class _IndexResp(Response):
        def __init__(self, body: bytes) -> None:
            super().__init__(status=200)
            self.content = body

    payload = b"hello archive member"
    index = {
        "compression": "none",
        "members": {
            "pkg/mod.py": {
                "offset": 0,
                "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "mode": 0o644,
            }
        },
    }
    calls: dict[str, int] = {"n": 0}

    class Session:
        def __enter__(self) -> "Session":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def get(self, url: str, **kw: Any) -> Any:
            calls["n"] += 1
            if calls["n"] == 1:
                return Response(status=503, payload={"status": "error-server"})
            if "Range" in kw.get("headers", {}):
                calls["range"] = calls.get("range", 0) + 1
                if calls["range"] == 1:
                    return Response(status=429, payload={"status": "error-rateLimit"})
                return Response(data=payload, status=206)
            return _IndexResp(json.dumps(index).encode())

    client = Gofile(token="tok", auth_mode="api", retries=2)
    monkeypatch.setattr(client, "session", lambda: Session())
    monkeypatch.setattr(client, "pause", lambda attempt, end, retry_after=None: None)
    client.walk = lambda code, **kw: [  # type: ignore[method-assign]
        {"id": "i", "name": "x.tar.gftidx.json", "link": "https://store1.gofile.io/download/i/x"},
        {"id": "t", "name": "x.tar", "link": "https://store1.gofile.io/download/t/x"},
    ]
    out = tmp_path / "out"
    res = archive.archive_extract_member(client, "code", "pkg/mod.py", out)
    assert res["ok"] is True and res["size"] == len(payload)
    assert (out / "pkg" / "mod.py").read_bytes() == payload
    assert calls["n"] == 4
