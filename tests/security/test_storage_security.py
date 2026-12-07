import os

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import ANCHORED, SafeStore


@pytest.mark.skipif(not ANCHORED, reason="POSIX dirfd capability required")
def test_parent_swap_cannot_redirect_write(tmp_path):
    root = tmp_path / "owned"
    root.mkdir(mode=0o700)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file.part").write_bytes(b"KEEP")
    with SafeStore(root, {"name": "file"}) as store:
        root.rename(tmp_path / "moved")
        root.symlink_to(outside, target_is_directory=True)
        with store.open(".part", "wb") as f:
            f.write(b"anchored")
        store.commit()
    assert (outside / "file.part").read_bytes() == b"KEEP"
    assert not (outside / "file").exists()
    assert (tmp_path / "moved" / "file").read_bytes() == b"anchored"


@pytest.mark.skipif(not ANCHORED, reason="POSIX symlink protection test")
def test_leaf_swap_after_validation_cannot_truncate(tmp_path):
    outside = tmp_path / "valuable"
    outside.write_bytes(b"KEEP")
    with SafeStore(tmp_path, {"name": "file"}) as store:
        (tmp_path / "file.part").symlink_to(outside)
        with pytest.raises(GofileError):
            store.open(".part", "wb")
    assert outside.read_bytes() == b"KEEP"


def test_hardlinked_partial_not_truncated(tmp_path):
    outside = tmp_path / "valuable"
    outside.write_bytes(b"KEEP")
    try:
        os.link(outside, tmp_path / "file.part")
    except OSError:
        pytest.skip("Filesystem lacks hardlink support")
    with SafeStore(tmp_path, {"name": "file"}) as store:
        with pytest.raises(GofileError):
            store.open(".part", "wb")
    assert outside.read_bytes() == b"KEEP"


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_shared_writable_directory_rejected(tmp_path):
    root = tmp_path / "shared"
    root.mkdir()
    root.chmod(0o777)
    with pytest.raises(GofileError):
        with SafeStore(root, {"name": "file"}):
            pass


def test_two_writers_excluded(tmp_path):
    with SafeStore(tmp_path, {"name": "file"}):
        with pytest.raises(GofileError) as e:
            with SafeStore(tmp_path, {"name": "file"}):
                pass
        assert e.value.code == "BUSY"
    # Locks released on close; persistent lock inode is safe to reuse.
    with SafeStore(tmp_path, {"name": "file"}):
        pass


def test_atomic_commit_cannot_overwrite_new_destination(tmp_path):
    with SafeStore(tmp_path, {"name": "file"}) as store:
        with store.open(".part", "wb") as f:
            f.write(b"new")
        (tmp_path / "file").write_bytes(b"original")
        with pytest.raises(GofileError):
            store.commit()
    assert (tmp_path / "file").read_bytes() == b"original"


@pytest.mark.skipif(not ANCHORED, reason="POSIX named pipe")
def test_fifo_rejected_without_blocking(tmp_path):
    os.mkfifo(tmp_path / "file.part")
    with SafeStore(tmp_path, {"name": "file"}) as store:
        with pytest.raises(GofileError):
            store.open(".part", "wb")


def test_manifest_replacement_does_not_follow_symlink(tmp_path):
    outside = tmp_path / "valuable"
    outside.write_bytes(b"KEEP")
    with SafeStore(tmp_path, {"name": "file"}) as store:
        try:
            (tmp_path / "file.part.json").symlink_to(outside)
        except OSError:
            pytest.skip("Symlinks unavailable")
        store.write_manifest({"id": "test"})
        assert store.read_manifest() == {"id": "test"}
    assert outside.read_bytes() == b"KEEP"
