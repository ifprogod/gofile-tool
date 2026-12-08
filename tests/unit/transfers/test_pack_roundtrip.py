"""Pack upload/download roundtrip, including the zero-disk slice stream."""

import hashlib
import os
import re
import threading
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import Gofile


def test_pack_upload_and_pack_download_roundtrip(tmp_path: Path) -> None:
    source = tmp_path / "archive.iso"
    payload = os.urandom(2 * 1024 * 1024 + 500)
    source.write_bytes(payload)

    stored_blobs: dict[str, bytes] = {}
    folder_children: dict[str, dict[str, Any]] = {}
    seq = [0]
    lock = threading.Lock()

    client = Gofile(token="owner-tok", auth_mode="api")

    def fake_manage(action: str, target: Any = None, **kw: Any) -> dict[str, Any]:
        if action == "account":
            return {"status": "ok", "data": {"rootFolder": "rootF"}}
        assert action == "mkdir"
        return {"status": "ok", "data": {"id": "packF", "code": "PACKCODE"}}

    def fake_upload(path: Path, *, folder_id: str = "", public: bool = False) -> dict[str, Any]:
        data = Path(path).read_bytes()
        md5 = hashlib.md5(data, usedforsecurity=False).hexdigest()
        sha = hashlib.sha256(data).hexdigest()
        with lock:
            seq[0] += 1
            fid = f"partid{seq[0]}"
            stored_blobs[fid] = data
            folder_children[fid] = {
                "id": fid,
                "type": "file",
                "name": Path(path).name,
                "size": len(data),
                "md5": md5,
                "link": f"mem://{fid}",
            }
        return {"ok": True, "file_id": fid, "md5": md5, "sha256": sha, "size": len(data)}

    def fake_info(code: str, **kw: Any) -> dict[str, Any]:
        return {
            "status": "ok",
            "data": {
                "id": "packF",
                "code": "PACKCODE",
                "type": "folder",
                "children": folder_children,
            },
        }

    def fake_download(code: str, outdir: Path, **kw: Any) -> list[dict[str, Any]]:
        out = []
        for fid, meta in folder_children.items():
            dst = Path(outdir) / meta["name"]
            dst.write_bytes(stored_blobs[fid])
            out.append({"file": meta["name"], "path": str(dst), "ok": True})
        return out

    client.manage = fake_manage  # type: ignore[method-assign]
    client.upload = fake_upload  # type: ignore[method-assign]
    client.info = fake_info  # type: ignore[method-assign]
    client.download = fake_download  # type: ignore[method-assign]

    up = client.pack_upload(source, chunk_size=1024 * 1024, workers=2)
    assert up["ok"] is True and up["part_count"] == 3

    restored_dir = tmp_path / "restored"
    dl = client.pack_download("PACKCODE", restored_dir, workers=2)
    assert dl["ok"] is True and dl["verified"] is True
    assert (restored_dir / "archive.iso").read_bytes() == payload


def test_zero_disk_pack_upload_slice_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import gofile_tool.transfers.pack as pack_mod

    payload = os.urandom(2 * 1024 * 1024 + 12345)
    src = tmp_path / "big.bin"
    src.write_bytes(payload)

    received_parts: dict[str, bytes] = {}
    part_counter = {"n": 0}

    class FakeUploadResp:
        def __init__(self, data: dict[str, Any]) -> None:
            self.status_code = 200
            self.headers: dict[str, str] = {}
            self._data = data

        def __enter__(self) -> "FakeUploadResp":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def json(self) -> dict[str, Any]:
            return {"status": "ok", "data": self._data}

    class FakeSession:
        def __enter__(self) -> "FakeSession":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def post(self, url: str, data: Any, headers: dict[str, str], **kw: Any) -> FakeUploadResp:
            raw_multipart = data.read()
            m = re.search(rb'filename="([^"]+)"\r\nContent-Type: [^\r\n]+\r\n\r\n', raw_multipart)
            assert m is not None
            fname = m.group(1).decode("utf-8")
            start = m.end()
            end_idx = raw_multipart.rfind(b"\r\n--")
            file_bytes = raw_multipart[start:end_idx]
            received_parts[fname] = file_bytes
            part_counter["n"] += 1
            fid = f"fid_{part_counter['n']}"
            return FakeUploadResp(
                {
                    "id": fid,
                    "name": fname,
                    "size": len(file_bytes),
                    "md5": hashlib.md5(file_bytes, usedforsecurity=False).hexdigest(),
                    "downloadPage": "https://gofile.io/d/PACKZ",
                    "code": "PACKZ",
                }
            )

    client = Gofile(token="owner-tok", auth_mode="api")
    monkeypatch.setattr(client, "session", lambda: FakeSession())
    monkeypatch.setattr(
        client,
        "manage",
        lambda action, *a, **k: (
            {"status": "ok", "data": {"rootFolder": "rootF"}}
            if action == "account"
            else {"status": "ok", "data": {"id": "packFolderId"}}
        ),
    )
    monkeypatch.setattr(
        client,
        "info",
        lambda code, **k: {"status": "ok", "data": {"id": "packFolderId", "code": "PACKZ"}},
    )
    assert pack_mod._can_stream_directly(client) is True
    up = client.pack_upload(src, chunk_size=1024 * 1024, workers=4)
    assert up["ok"] is True and up["part_count"] == 3
    assert "big.bin.part.000000" in received_parts
    assert (
        received_parts["big.bin.part.000000"]
        + received_parts["big.bin.part.000001"]
        + received_parts["big.bin.part.000002"]
        == payload
    )
    client.close()
