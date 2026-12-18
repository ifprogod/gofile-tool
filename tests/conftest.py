import atexit
import os
import shutil
import tempfile

import pytest

from gofile_tool.api import transport as transport
from gofile_tool.transfers import download_worker as transfers
from gofile_tool.transfers import upload as uploads
from tests.fixtures.service import service
from tests.support.http import g, metadata  # noqa: F401 -- shared pytest fixtures

# Give this pytest process a private temp root. The runtime lock directory
# (`{tempdir}/gft-locks-{uid}`) and every TemporaryDirectory share it, so two
# concurrent test runs used to meet on the same inode-keyed lock files and
# fail each other with a spurious BUSY (observed once under a parallel gate).
# Isolating temp per process makes cross-process lock collisions impossible;
# child processes inherit TMPDIR and stay inside the same private root.
# Setting `tempfile.tempdir` directly also overrides any earlier gettempdir()
# cache, so the block stays correct regardless of import order.
_PROCESS_TMP = tempfile.mkdtemp(prefix="gft-tests-")
os.environ["TMPDIR"] = _PROCESS_TMP
tempfile.tempdir = _PROCESS_TMP
atexit.register(shutil.rmtree, _PROCESS_TMP, ignore_errors=True)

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
