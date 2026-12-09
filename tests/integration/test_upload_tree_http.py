"""Real local HTTP/multipart roundtrip; not a live GoFile compatibility claim."""

from gofile_tool import Gofile


def test_recursive_upload_and_resume(tmp_path, fake_service):
    _, server = fake_service
    root = tmp_path / "source"
    (root / "a/b").mkdir(parents=True)
    (root / "empty").mkdir()
    (root / "top.txt").write_bytes(b"top")
    (root / "a/b/nested.bin").write_bytes(b"nested")
    client = Gofile(token="owner", auth_mode="api", limit_rate=1000000)
    result = client.upload_tree(root, "upload-root", tmp_path / "job")
    assert result["failed"] == 0 and result["completed"] == 2
    assert len(server["created_folders"]) == 3
    assert list(server["files"].values()) == [b"nested", b"top"]
    resumed = client.upload_tree(root, "upload-root", tmp_path / "job", resume=True)
    assert resumed["failed"] == 0
    assert all(item["skipped"] for item in resumed["files"])
    assert len(server["uploads"]) == 2


def test_crash_after_confirmed_upload_does_not_duplicate(tmp_path, fake_service):
    import subprocess
    import sys

    base, server = fake_service
    root = tmp_path / "source"
    root.mkdir()
    (root / "file").write_bytes(b"crash fixture")
    job = tmp_path / "job"
    script = f"""
import os
from gofile_tool import Gofile
from gofile_tool.api import transport
from gofile_tool.transfers import upload
from gofile_tool.jobs.journal import Journal
transport.client.API = {base!r}
upload.UPLOAD_URL = {base!r} + '/uploadfile'
original = Journal.write
def crash(self, state):
    original(self, state)
    if state['files'] and all(r['state'] == 'done' for r in state['files'].values()):
        os._exit(91)
Journal.write = crash
Gofile(token='owner', auth_mode='api').upload_tree({str(root)!r}, 'upload-root', {str(job)!r})
"""
    result = subprocess.run([sys.executable, "-c", script], timeout=20)
    assert result.returncode == 91
    assert len(server["uploads"]) == 1
    client = Gofile(token="owner", auth_mode="api")
    resumed = client.upload_tree(root, "upload-root", job, resume=True)
    assert resumed["failed"] == 0 and resumed["files"][0]["skipped"]
    assert len(server["uploads"]) == 1
