import os

import pytest

from gofile_tool.api import transport as transport
from gofile_tool.transfers import download_worker as transfers
from gofile_tool.transfers import upload as uploads
from tests.fixtures.service import service
from tests.support.http import g, metadata  # noqa: F401 -- shared pytest fixtures

os.environ.setdefault("HYPOTHESIS_STORAGE_DIRECTORY", ".cache/hypothesis")


@pytest.fixture(autouse=True)
def isolate_transfer_telemetry(tmp_path, monkeypatch):
    """Keep transfer telemetry inside the test's tmp dir instead of the real XDG state home."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    from gofile_tool import telemetry

    # Tests may patch os.name (e.g. WindowsPath branches): teardown must never fail.
    def _drop_session() -> None:
        try:
            telemetry.end_session()
        except Exception:
            pass

    _drop_session()
    yield
    _drop_session()


@pytest.fixture(autouse=True)
def isolate_ambient_proxy_environment(monkeypatch):
    """Keep tests independent of runner proxy settings; proxy tests opt in explicitly."""
    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fake_service(monkeypatch):
    with service() as (base, state):
        monkeypatch.setattr(transport, "API", base)
        monkeypatch.setattr(uploads, "UPLOAD_URL", base + "/uploadfile")
        original = transfers.trusted_download_url

        def fixture_only(url):
            if isinstance(url, str) and url.startswith(base + "/store/"):
                return url
            return original(url)

        monkeypatch.setattr(transfers.http, "trusted_download_url", fixture_only)
        monkeypatch.setattr(transfers.transfer, "trusted_download_url", fixture_only)
        yield base, state
