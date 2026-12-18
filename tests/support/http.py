import hashlib
import json
from unittest.mock import Mock

import pytest

from gofile_tool import core

TOKEN = "test-token-not-a-real-secret"


class Response:
    def __init__(self, data=b"abc", status=200, headers=None, payload=None):
        self.data, self.status_code = data, status
        self.headers = headers or {}
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def close(self):
        pass

    def json(self):
        if self.payload is None:
            raise ValueError("not json")
        return self.payload

    def iter_content(self, size):
        if isinstance(self.data, Exception):
            raise self.data
        yield self.data


@pytest.fixture
def g():
    return core.Gofile(token=TOKEN, retries=0)


@pytest.fixture
def metadata():
    return {
        "id": "file-id",
        "name": "test.bin",
        "link": "https://store1.gofile.io/a",
        "size": 3,
        "md5": hashlib.md5(b"abc").hexdigest(),
    }


def network(monkeypatch, g, responses):
    s = Mock()
    s.__enter__ = Mock(return_value=s)
    s.__exit__ = Mock(return_value=False)
    s.get.side_effect = responses
    s.request.side_effect = responses
    monkeypatch.setattr(g, "session", lambda: s)
    return s


def partial(tmp_path, f, data):
    (tmp_path / "test.bin.part").write_bytes(data)
    (tmp_path / "test.bin.part.json").write_text(
        json.dumps({k: f.get(k) for k in ("id", "size", "md5")})
    )
