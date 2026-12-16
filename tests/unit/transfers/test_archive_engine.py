"""Archive engine: zstd/xz seekable index, x25519 encryption, member extraction edges."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import Gofile
from gofile_tool.errors import GofileError
from gofile_tool.transfers import archive, crypto
from tests.support.repo_client import FakeResp, InMemoryGofileRepoClient


def _tar_header(name: str, size: int) -> bytes:
    """Build a single POSIX tar header that declares `size` bytes of payload."""
    header = bytearray(b"\0" * 512)
    header[0 : len(name)] = name.encode("utf-8")
    header[100:108] = b"0000644\x00"
    header[108:116] = b"0000000\x00"
    header[116:124] = b"0000000\x00"
    header[124:136] = ("%011o\x00" % size).encode("ascii")
    header[136:148] = b" " * 12
    header[148:156] = b" " * 8
    header[156:157] = b"0"
    header[257:263] = b"ustar\x00"
    header[263:265] = b"00"
    checksum = sum(header)
    header[148:156] = ("%06o\x00 " % checksum).encode("ascii")
    return bytes(header)


def _upload_indexed_archive(client: Any, tmp_path: Path, *, empty_member: bool = False) -> Any:
    src = tmp_path / "proj"
    (src / "pkg").mkdir(parents=True, exist_ok=True)
    (src / "pkg" / "mod.py").write_bytes(b"VALUE = 42\n" * 100)
    if empty_member:
        (src / "empty.txt").write_bytes(b"")
    return archive.archive_upload(
        client, src, folder_id="root1", compression="none", with_index=True
    )


def test_index_upload_uses_parent_folder_returned_by_upload_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "project"
    src.mkdir()
    (src / "note.txt").write_text("indexed", encoding="utf-8")
    client = Gofile(token="owner-token", auth_mode="api")
    uploaded_parents: list[Any] = []

    class Session:
        def __enter__(self) -> "Session":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(self, url: str, **kwargs: Any) -> FakeResp:
            fields = getattr(kwargs["data"], "fields", {})
            uploaded_parents.append(fields.get("folderId"))
            upload_number = len(uploaded_parents)
            return FakeResp(
                200,
                json.dumps(
                    {
                        "status": "ok",
                        "data": {"id": f"uploaded-{upload_number}", "parentFolder": "server-root"},
                    }
                ).encode("utf-8"),
                {},
            )

    monkeypatch.setattr(client, "session", lambda: Session())
    result = archive.archive_upload(client, src, compression="none", with_index=True)
    assert uploaded_parents == [None, "server-root"]
    assert result["index_file_id"] == "uploaded-2"
    client.close()


@pytest.mark.parametrize(
    "folder_id,upload_result",
    [
        (None, {"file_id": "archive"}),
        ("", {"file_id": "archive", "folder_id": ""}),
    ],
)
def test_index_upload_requires_a_confirmed_parent_folder(
    tmp_path: Path, folder_id: Any, upload_result: dict[str, str]
) -> None:
    src = tmp_path / "project"
    src.mkdir()
    (src / "note.txt").write_text("indexed", encoding="utf-8")

    class Client:
        deadline = 1

        def upload(self, *_args: Any, **_kwargs: Any) -> dict[str, str]:
            return upload_result

    with pytest.raises(GofileError) as error:
        archive.archive_upload(
            Client(), src, folder_id=folder_id, compression="none", with_index=True
        )
    assert error.value.code == "PARTIAL_FAILURE"
    assert "index was not uploaded" in str(error.value)


@pytest.mark.parametrize(
    "failure,reason",
    [
        (GofileError("NETWORK_ERROR", "upload failed"), "NETWORK_ERROR"),
        (OSError("disk failed"), "FILESYSTEM_ERROR"),
    ],
)
def test_index_upload_failure_reports_partial_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception, reason: str
) -> None:
    src = tmp_path / "project"
    src.mkdir()
    (src / "note.txt").write_text("indexed", encoding="utf-8")

    class Client:
        deadline = 1

        def upload(self, *_args: Any, **_kwargs: Any) -> dict[str, str]:
            return {"file_id": "archive"}

    def fail_index_upload(*_args: Any, **_kwargs: Any) -> Any:
        raise failure

    upload_module = importlib.import_module("gofile_tool.transfers.archive.upload")
    monkeypatch.setattr(upload_module, "_upload_raw_buffer", fail_index_upload)
    with pytest.raises(GofileError) as error:
        archive.archive_upload(Client(), src, folder_id="root", compression="none", with_index=True)
    assert error.value.code == "PARTIAL_FAILURE"
    assert reason in str(error.value)
    assert "inspect the remote folder" in str(error.value)


def test_archive_zstd_xz_seekable_index_and_x25519(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "proj"
    (src / "pkg").mkdir(parents=True)
    (src / "pkg" / "mod.py").write_bytes(b"VALUE = 42\n" * 100)
    (src / "README.txt").write_bytes(b"hello seekable tar\n")

    # 1. Zstandard (.tar.zst) upload + download round-trip
    z_up = archive.archive_upload(client, src, folder_id="root1", compression="zstd")
    assert z_up["compression"] == "zst"
    z_out = tmp_path / "z_out"
    z_dl = archive.archive_download(client, "root1", z_out)
    assert z_dl["extracted_count"] == 2
    assert (z_out / "pkg" / "mod.py").read_bytes() == (src / "pkg" / "mod.py").read_bytes()

    # 2. XZ (.tar.xz) + X25519 recipient encryption round-trip
    client.folders["xz-dir"] = {"id": "xz-dir", "name": "xz", "type": "folder", "children": {}}
    x_kp = crypto.generate_x25519_keypair()
    xz_up = archive.archive_upload(
        client,
        src,
        folder_id="xz-dir",
        compression="xz",
        recipient_pubkey=x_kp["public_key"],
    )
    assert xz_up["encrypted"] is True
    xz_out = tmp_path / "xz_out"
    with pytest.raises(GofileError, match="GFTENC-encrypted"):
        archive.archive_download(client, "xz-dir", xz_out)
    xz_dl = archive.archive_download(client, "xz-dir", xz_out, private_key=x_kp["private_key"])
    assert xz_dl["decrypted"] is True and xz_dl["extracted_count"] == 2

    # 3. Uncompressed .tar + .gftidx.json single-member HTTP Range extraction
    client.folders["idx-dir"] = {"id": "idx-dir", "name": "idx", "type": "folder", "children": {}}
    with pytest.raises(GofileError, match="requires `compression='none'`"):
        archive.archive_upload(client, src, folder_id="idx-dir", compression="gz", with_index=True)
    idx_up = archive.archive_upload(
        client, src, folder_id="idx-dir", compression="none", with_index=True
    )
    assert idx_up["indexed_members"] == 2
    single_out = tmp_path / "single_out"
    ext_res = archive.archive_extract_member(client, "idx-dir", "pkg/mod.py", single_out)
    assert ext_res["ok"] is True
    assert (single_out / "pkg" / "mod.py").read_bytes() == (src / "pkg" / "mod.py").read_bytes()
    with pytest.raises(GofileError, match="already exists"):
        archive.archive_extract_member(client, "idx-dir", "pkg/mod.py", single_out)
    with pytest.raises(GofileError, match="not found in archive index"):
        archive.archive_extract_member(client, "idx-dir", "missing.txt", single_out)

    # Missing zstandard error branch
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ImportError("no zstd")),
    )
    with pytest.raises(GofileError, match="gofile-tool\\[zstd\\]"):
        archive._zstd_module()


def test_archive_unsupported_compression_and_truncated_tar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "s"
    src.mkdir()
    (src / "a.txt").write_bytes(b"data")
    with pytest.raises(GofileError, match="Unsupported archive compression"):
        archive.build_deterministic_archive(src, tmp_path / "out.tar", compression="bz2")

    broken = tmp_path / "broken.tar"
    broken.write_bytes(_tar_header("a.txt", 100) + b"short" + b"\0" * (1024 - 517))

    class _TruncatedTarSource:
        """Expose only five payload bytes for a member whose header declares 100."""

        def __init__(self, path: Path) -> None:
            self._path = path
            self._fh: Any = None

        def __enter__(self) -> "_TruncatedTarSource":
            self._fh = self._path.open("rb")
            return self

        def __exit__(self, *args: object) -> None:
            if self._fh is not None:
                self._fh.close()

        def seek(self, offset: int, whence: int = 0) -> int:
            return self._fh.seek(offset, whence)

        def tell(self) -> int:
            return self._fh.tell()

        def read(self, size: int = -1) -> bytes:
            pos = self._fh.tell()
            if pos >= 512 and size is not None and size > 1:
                return self._fh.read(min(size, max(0, 517 - pos)))
            return self._fh.read(size)

    monkeypatch.setattr(archive.build, "open_source", lambda path: _TruncatedTarSource(Path(path)))
    monkeypatch.setattr(
        archive.download, "open_source", lambda path: _TruncatedTarSource(Path(path))
    )
    monkeypatch.setattr(
        archive.extract, "open_source", lambda path: _TruncatedTarSource(Path(path))
    )
    with pytest.raises(GofileError, match="Truncated tar data"):
        archive.build_tar_index(broken)


def test_archive_extract_member_error_branches(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    client.folders["noindex"] = {
        "id": "noindex",
        "name": "noindex",
        "type": "folder",
        "children": {},
    }
    with pytest.raises(GofileError, match="does not contain a `.gftidx.json`"):
        archive.archive_extract_member(client, "noindex", "pkg/mod.py", tmp_path / "x1")

    # A folder holding several indexed archives is ambiguous, not empty.
    client.folders["two"] = {
        "id": "two",
        "name": "two",
        "type": "folder",
        "children": {
            "i1": {
                "id": "i1",
                "type": "file",
                "name": "a.tar.gftidx.json",
                "link": "https://store.invalid/i1",
            },
            "i2": {
                "id": "i2",
                "type": "file",
                "name": "b.tar.gftidx.json",
                "link": "https://store.invalid/i2",
            },
        },
    }
    with pytest.raises(GofileError) as exc_two:
        archive.archive_extract_member(client, "two", "pkg/mod.py", tmp_path / "x1b")
    assert exc_two.value.code == "INVALID_INPUT"
    assert "2 `.gftidx.json` indexes" in str(exc_two.value)
    assert "a.tar.gftidx.json, b.tar.gftidx.json" in str(exc_two.value)

    _upload_indexed_archive(client, tmp_path)
    index_url = next(
        str(entry["link"])
        for entry in client.folders["root1"]["children"].values()
        if str(entry["name"]).endswith(".gftidx.json")
    )
    next(
        str(entry["link"])
        for entry in client.folders["root1"]["children"].values()
        if str(entry["name"]).endswith(".tar")
    )

    client.http_status_override[index_url] = 500
    with pytest.raises(GofileError, match="Archive index fetch failed with HTTP 500"):
        archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "x2")
    del client.http_status_override[index_url]

    # A client without a token registers a fresh account first.
    client.token = ""
    res = archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "x2b")
    assert res["ok"] is True and client.token == "tok-fresh"

    # The indexed tar itself is missing from the remote folder.
    tar_key = next(
        key
        for key, entry in client.folders["root1"]["children"].items()
        if str(entry["name"]).endswith(".tar")
    )
    del client.folders["root1"]["children"][tar_key]
    with pytest.raises(GofileError, match="Indexed tar archive not found"):
        archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "x3")


def test_archive_extract_member_range_failures(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    _upload_indexed_archive(client, tmp_path)
    tar_url = next(
        str(entry["link"])
        for entry in client.folders["root1"]["children"].values()
        if str(entry["name"]).endswith(".tar")
    )
    body = client.http_blobs[tar_url]

    # 1) The server ignores the Range header and answers with 200.
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, body, {}) if url == tar_url and "Range" in headers else None
    )
    with pytest.raises(GofileError, match="Archive member range fetch failed with HTTP 200"):
        archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "r1")

    # 2) The Range response is truncated.
    client.get_hook = lambda url, headers, kw: (
        FakeResp(206, body[:16], {}) if url == tar_url and "Range" in headers else None
    )
    with pytest.raises(GofileError, match="Truncated HTTP Range member payload"):
        archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "r2")

    # 3) The extracted bytes no longer match the recorded digest.
    client.get_hook = None
    index_url = next(
        str(entry["link"])
        for entry in client.folders["root1"]["children"].values()
        if str(entry["name"]).endswith(".gftidx.json")
    )
    index_doc = json.loads(client.http_blobs[index_url].decode("utf-8"))
    offset = int(index_doc["members"]["pkg/mod.py"]["offset"])
    tampered = bytearray(client.http_blobs[tar_url])
    tampered[offset : offset + 8] = b"XXXXXXXX"
    client.http_blobs[tar_url] = bytes(tampered)
    with pytest.raises(GofileError, match="failed SHA-256 verification"):
        archive.archive_extract_member(client, "root1", "pkg/mod.py", tmp_path / "r3")

    # 4) An empty chunk inside the Range stream is skipped.
    client2 = InMemoryGofileRepoClient()
    _upload_indexed_archive(client2, tmp_path)
    tar_url2 = next(
        str(entry["link"])
        for entry in client2.folders["root1"]["children"].values()
        if str(entry["name"]).endswith(".tar")
    )
    body2 = client2.http_blobs[tar_url2]

    def _ranged_empty(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url != tar_url2 or "Range" not in headers:
            return None
        lo_s, hi_s = str(headers["Range"])[6:].split("-", 1)
        lo, hi = int(lo_s), int(hi_s)
        sl = body2[lo : hi + 1]
        return FakeResp(206, sl, {}, chunks=[b"", sl])

    client2.get_hook = _ranged_empty
    res = archive.archive_extract_member(client2, "root1", "pkg/mod.py", tmp_path / "r4")
    assert res["ok"] is True


def test_archive_extract_member_zero_length_member(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    _upload_indexed_archive(client, tmp_path, empty_member=True)
    res = archive.archive_extract_member(client, "root1", "empty.txt", tmp_path / "zero")
    assert res["ok"] is True and res["size"] == 0
    assert (tmp_path / "zero" / "empty.txt").read_bytes() == b""
