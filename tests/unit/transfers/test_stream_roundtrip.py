"""Zero-disk stream upload and stream download roundtrip."""

import hashlib
import io
from typing import Any

import pytest

from gofile_tool import Gofile


def test_stream_upload_and_stream_download_zero_disk_roundtrip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = b"streamed-pipe-payload-" * 5000
    expected_md5 = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    expected_sha = hashlib.sha256(payload).hexdigest()

    captured_upload: dict[str, bytes] = {}

    class FakeUpResp:
        status_code = 200
        headers: dict[str, str] = {}

        def __enter__(self) -> "FakeUpResp":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def json(self) -> dict[str, Any]:
            return {
                "status": "ok",
                "data": {
                    "id": "streamFid",
                    "name": "backup.zst",
                    "size": len(payload),
                    "md5": expected_md5,
                    "downloadPage": "https://gofile.io/d/STRMCODE",
                    "code": "STRMCODE",
                },
            }

    class FakeDlResp:
        status_code = 200
        headers: dict[str, str] = {"Content-Encoding": "identity"}

        def __enter__(self) -> "FakeDlResp":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def iter_content(self, chunk_size: int = 1048576):  # type: ignore[no-untyped-def]
            yield payload[:4096]
            yield payload[4096:]

        def close(self) -> None:
            pass

    class FakeStreamSession:
        def __enter__(self) -> "FakeStreamSession":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def post(self, url: str, data: Any, headers: dict[str, str], **kw: Any) -> FakeUpResp:
            captured_upload["raw"] = b"".join(data)
            return FakeUpResp()

        def get(self, url: str, **kw: Any) -> FakeDlResp:
            return FakeDlResp()

    client = Gofile(token="owner-tok", auth_mode="api")
    monkeypatch.setattr(client, "session", lambda: FakeStreamSession())
    up = client.stream_upload(io.BytesIO(payload), "backup.zst")
    assert up["ok"] is True and up["verified_remote"] is True
    assert up["sha256"] == expected_sha and up["size"] == len(payload)
    assert payload in captured_upload["raw"]

    client.walk = lambda code, **kw: [  # type: ignore[method-assign]
        {
            "id": "streamFid",
            "name": "backup.zst",
            "size": len(payload),
            "md5": expected_md5,
            "link": "https://store1.gofile.io/download/web/streamFid/backup.zst",
            "canAccess": True,
        }
    ]
    sink = io.BytesIO()
    dl = client.stream_download("STRMCODE", sink)
    assert dl["ok"] is True and dl["verified"] is True
    assert sink.getvalue() == payload and dl["sha256"] == expected_sha
    client.close()
