"""Stream I/O: seekable-source replay on upload and read-timeout classification."""

from __future__ import annotations

import io
from typing import Any

import pytest
import requests

from gofile_tool import Gofile
from gofile_tool.errors import GofileError
from gofile_tool.transfers import stream_io
from tests.support.http import Response


class _StreamSession:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.bodies: list[bytes] = []

    def __enter__(self) -> "_StreamSession":
        return self

    def __exit__(self, *a: object) -> None:
        pass

    def post(self, url: str, data: Any, headers: dict[str, str], **kw: Any) -> Any:
        self.bodies.append(b"".join(data))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def get(self, url: str, **kw: Any) -> Any:
        return self.responses.pop(0)


class _UpResp:
    status_code = 200
    headers: dict[str, str] = {}

    def __enter__(self) -> "_UpResp":
        return self

    def __exit__(self, *a: object) -> None:
        pass

    def json(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "data": {
                "id": "streamFid",
                "name": "a.bin",
                "size": 3,
                "md5": "900150983cd24fb0d6963f7d28e17f72",
            },
        }


class _DownResp:
    status_code = 200
    headers: dict[str, str] = {}

    def __init__(self, exc: BaseException | None = None) -> None:
        self.exc = exc

    def __enter__(self) -> "_DownResp":
        return self

    def __exit__(self, *a: object) -> None:
        pass

    def iter_content(self, chunk_size: int = 1048576) -> Any:
        yield b"a"
        if self.exc is not None:
            raise self.exc
        yield b"bc"


def _stream_client(monkeypatch: pytest.MonkeyPatch, session: _StreamSession) -> Gofile:
    client = Gofile(token="owner-tok", auth_mode="api")
    monkeypatch.setattr(client, "session", lambda: session)
    client.pause = lambda attempt, end, retry_after=None: None  # type: ignore[method-assign]
    return client


def test_stream_upload_replays_seekable_sources_only(monkeypatch: pytest.MonkeyPatch) -> None:
    flaky = _StreamSession([Response(status=503, payload={"status": "error-server"}), _UpResp()])
    client = _stream_client(monkeypatch, flaky)
    client.retries = 2
    res = stream_io.stream_upload(client, io.BytesIO(b"abc"), "a.bin")
    assert res["ok"] is True and len(flaky.bodies) == 2
    assert all(b"abc" in body for body in flaky.bodies)

    class Pipe(io.RawIOBase):
        def __init__(self) -> None:
            super().__init__()
            self.sent = False

        def readable(self) -> bool:
            return True

        def seekable(self) -> bool:
            return False

        def read(self, size: int = -1) -> bytes:
            if self.sent:
                return b""
            self.sent = True
            return b"abc"

    limited = _StreamSession([Response(status=503, payload={"status": "error-server"})])
    pipe_client = _stream_client(monkeypatch, limited)
    pipe_client.retries = 2
    with pytest.raises(GofileError) as exc:
        stream_io.stream_upload(pipe_client, Pipe(), "a.bin")
    assert exc.value.code == "NETWORK_ERROR" and len(limited.bodies) == 1
    assert "gave up after 1 attempt(s)" in str(exc.value)

    never = _StreamSession([requests.ConnectTimeout("connect")])
    never_client = _stream_client(monkeypatch, never)
    never_client.retries = 0
    with pytest.raises(GofileError) as exc2:
        stream_io.stream_upload(never_client, io.BytesIO(b"abc"), "a.bin")
    assert exc2.value.code == "NETWORK_ERROR" and len(never.bodies) == 1

    unknown = _StreamSession([requests.ReadTimeout("read")])
    unknown_client = _stream_client(monkeypatch, unknown)
    unknown_client.retries = 2
    with pytest.raises(GofileError, match="No automatic replay was attempted"):
        stream_io.stream_upload(unknown_client, io.BytesIO(b"abc"), "a.bin")
    assert len(unknown.bodies) == 1

    denied = _StreamSession([Response(status=403, payload={"status": "error-wrongToken"})])
    denied_client = _stream_client(monkeypatch, denied)
    denied_client.retries = 2
    with pytest.raises(GofileError) as exc3:
        stream_io.stream_upload(denied_client, io.BytesIO(b"abc"), "a.bin")
    assert exc3.value.code == "ACCESS_DENIED" and len(denied.bodies) == 1


def test_stream_download_read_timeout_is_a_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _stream_client(monkeypatch, _StreamSession([]))
    client.walk = lambda code, **kw: [  # type: ignore[method-assign]
        {
            "id": "f",
            "name": "a.bin",
            "size": 3,
            "md5": "900150983cd24fb0d6963f7d28e17f72",
            "link": "https://store1.gofile.io/download/web/f/a.bin",
            "canAccess": True,
        }
    ]
    monkeypatch.setattr(
        client, "session", lambda: _StreamSession([_DownResp(requests.ReadTimeout("read"))])
    )
    with pytest.raises(GofileError) as exc:
        stream_io.stream_download(client, "CODE", io.BytesIO())
    assert exc.value.code == "NETWORK_ERROR" and exc.value.retryable is True
    assert "read timeout" in str(exc.value)
