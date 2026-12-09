"""A download cleanup failure must not erase its result or primary failure."""

import json

import pytest

from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers import download_worker
from tests.support.http import Response, network


@pytest.mark.parametrize("released", [False, True])
@pytest.mark.parametrize("scenario", ["download", "existing", "schema", "filesystem", "unexpected"])
def test_download_close_failure_preserves_outcome(
    tmp_path, monkeypatch, g, metadata, released, scenario
):
    real_close = SafeStore.close
    seen = []

    def fail_close(store):
        seen.append(store)
        if released:
            real_close(store)
        raise OSError("injected private close detail")

    if scenario == "existing":
        (tmp_path / "test.bin").write_bytes(b"abc")
    elif scenario == "schema":
        metadata["md5"] = "malformed"
    elif scenario == "filesystem":

        def bad_url(value):
            raise OSError("primary filesystem fault")

        monkeypatch.setattr(download_worker.http, "trusted_download_url", bad_url)
        monkeypatch.setattr(download_worker.transfer, "trusted_download_url", bad_url)
    elif scenario == "unexpected":

        def bad_session():
            raise ValueError("primary unexpected fault")

        monkeypatch.setattr(g, "session", bad_session)
    if scenario == "download":
        network(monkeypatch, g, [Response()])
    try:
        with monkeypatch.context() as patch:
            patch.setattr(SafeStore, "close", fail_close)
            if scenario == "unexpected":
                with pytest.raises(ValueError, match="primary unexpected fault"):
                    g._get_one(metadata, tmp_path)
            elif scenario in ("schema", "filesystem"):
                result = g._get_one(metadata, tmp_path)
                expected_code = "SCHEMA_ERROR" if scenario == "schema" else "FILESYSTEM_ERROR"
                assert not result["ok"] and result["error"]["code"] == expected_code
                assert result.get("warnings")
                assert "injected private close detail" not in json.dumps(result)
            else:
                # Preserve existing SDK behavior after an otherwise successful
                # transfer: close failure is still raised, not returned as success.
                with pytest.raises(OSError, match="injected private close detail"):
                    g._get_one(metadata, tmp_path)
                assert (tmp_path / "test.bin").read_bytes() == b"abc"
            assert len(seen) == 1
    finally:
        if not released:
            for store in seen:
                real_close(store)
