"""Canonical release sdist keeps payloads while normalizing archive metadata."""

import errno
import gzip
import io
import os
import stat
import tarfile
from pathlib import Path

import pytest

from tools.quality.reproducible_sdist import normalize_sdist


def _archive(path, timestamp, payload=b"content", name="package/file.txt"):
    with path.open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=timestamp) as compressed:
            with tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as archive:
                directory = tarfile.TarInfo("package")
                directory.type = tarfile.DIRTYPE
                directory.mode = 0o755
                directory.mtime = timestamp
                archive.addfile(directory)
                entry = tarfile.TarInfo(name)
                entry.size = len(payload)
                entry.mode = 0o644
                entry.mtime = timestamp
                entry.pax_headers = {"mtime": str(timestamp)}
                archive.addfile(entry, io.BytesIO(payload))


def test_normalize_is_reproducible_and_preserves_payload(tmp_path):
    first, second = tmp_path / "a.tar.gz", tmp_path / "b.tar.gz"
    _archive(first, 100)
    _archive(second, 200)
    a, b = tmp_path / "a.out.tar.gz", tmp_path / "b.out.tar.gz"
    normalize_sdist(first, a, 42)
    normalize_sdist(second, b, 42)
    assert a.read_bytes() == b.read_bytes()
    with tarfile.open(a, "r:gz") as archive:
        item = archive.getmember("package/file.txt")
        assert archive.extractfile(item).read() == b"content"
        assert item.mode == 0o644 and item.mtime == 42


def test_normalize_falls_back_when_hard_links_are_unsupported(tmp_path, monkeypatch):
    source, output = tmp_path / "source.tar.gz", tmp_path / "portable.tar.gz"
    _archive(source, 100, payload=b"portable payload")

    def no_hard_links(*args, **kwargs):
        raise OSError(errno.EPERM, "hard links are disabled")

    monkeypatch.setattr(os, "link", no_hard_links)
    normalize_sdist(source, output, 42)
    with tarfile.open(output, "r:gz") as archive:
        assert archive.extractfile("package/file.txt").read() == b"portable payload"


def test_normalize_falls_back_when_os_has_no_link_api(tmp_path, monkeypatch):
    source, output = tmp_path / "source.tar.gz", tmp_path / "portable.tar.gz"
    _archive(source, 100)
    monkeypatch.delattr(os, "link")
    normalize_sdist(source, output, 42)
    assert output.is_file()


@pytest.mark.parametrize(
    "error", [AttributeError("link unavailable"), OSError(errno.EPERM, "no links")]
)
def test_fallback_matches_hard_link_bytes_and_mode(tmp_path, monkeypatch, error):
    source = tmp_path / "source.tar.gz"
    baseline, fallback = tmp_path / "baseline.tar.gz", tmp_path / "fallback.tar.gz"
    _archive(source, 100)
    normalize_sdist(source, baseline, 42)

    def unavailable(*args, **kwargs):
        raise error

    monkeypatch.setattr(os, "link", unavailable, raising=False)
    normalize_sdist(source, fallback, 42)
    assert fallback.read_bytes() == baseline.read_bytes()
    assert stat.S_IMODE(fallback.stat().st_mode) == stat.S_IMODE(baseline.stat().st_mode)
    assert not list(tmp_path.glob(".sdist-*.tmp"))


def test_fallback_refuses_output_created_during_publication(tmp_path, monkeypatch):
    source, output = tmp_path / "source.tar.gz", tmp_path / "existing.tar.gz"
    _archive(source, 100)

    def unavailable(src, dst):
        Path(dst).write_bytes(b"another process won")
        raise AttributeError("link unavailable")

    monkeypatch.setattr(os, "link", unavailable, raising=False)
    with pytest.raises(FileExistsError):
        normalize_sdist(source, output, 42)
    assert output.read_bytes() == b"another process won"
    assert not list(tmp_path.glob(".sdist-*.tmp"))


def test_fallback_copy_failure_removes_only_its_partial_output(tmp_path, monkeypatch):
    source, output = tmp_path / "source.tar.gz", tmp_path / "partial.tar.gz"
    _archive(source, 100)
    monkeypatch.setattr(
        os, "link", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EPERM, "no links"))
    )

    def partial_copy(source_file, destination_file, length=0):
        destination_file.write(b"partial")
        raise OSError("copy failed")

    monkeypatch.setattr("tools.quality.reproducible_sdist.shutil.copyfileobj", partial_copy)
    with pytest.raises(OSError, match="copy failed"):
        normalize_sdist(source, output, 42)
    assert not output.exists()
    assert not list(tmp_path.glob(".sdist-*.tmp"))


def test_link_race_collision_is_not_overwritten(tmp_path, monkeypatch):
    source, output = tmp_path / "source.tar.gz", tmp_path / "raced.tar.gz"
    _archive(source, 100)

    def raced_link(src, dst):
        Path(dst).write_bytes(b"another process won")
        raise FileExistsError(dst)

    monkeypatch.setattr(os, "link", raced_link)
    with pytest.raises(FileExistsError):
        normalize_sdist(source, output, 42)
    assert output.read_bytes() == b"another process won"


def test_refuses_existing_output_without_modification(tmp_path):
    source, output = tmp_path / "source.tar.gz", tmp_path / "existing.tar.gz"
    _archive(source, 100)
    output.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        normalize_sdist(source, output, 42)
    assert output.read_bytes() == b"keep"


@pytest.mark.parametrize(
    "name", ["../escape", "/absolute", "package/../escape", "c:/bad", "package/./file.txt"]
)
def test_rejects_unsafe_member_names(tmp_path, name):
    source, output = tmp_path / "input.tar.gz", tmp_path / "out.tar.gz"
    _archive(source, 100, name=name)
    with pytest.raises(ValueError, match="Unsafe archive"):
        normalize_sdist(source, output, 42)
    assert not output.exists()


@pytest.mark.parametrize("epoch", [-1, 2**32])
def test_rejects_invalid_epoch(tmp_path, epoch):
    source = tmp_path / "input.tar.gz"
    _archive(source, 100)
    with pytest.raises(ValueError, match="epoch"):
        normalize_sdist(source, tmp_path / "out.tar.gz", epoch)


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE])
def test_rejects_links(tmp_path, kind):
    source, output = tmp_path / "input.tar.gz", tmp_path / "out.tar.gz"
    with tarfile.open(source, "w:gz") as archive:
        entry = tarfile.TarInfo("package/link")
        entry.type = kind
        entry.linkname = "../../outside"
        archive.addfile(entry)
    with pytest.raises(ValueError, match="Unsafe archive"):
        normalize_sdist(source, output, 42)
    assert not output.exists()


def test_release_workflow_uses_independent_source_archives():
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    workflow = (root / ".github/workflows/release.yml").read_text(encoding="utf-8")
    assert 'git archive HEAD | tar -x -C ".cache/source-$run"' in workflow
    assert 'cd ".cache/source-$run"' in workflow
    assert "diff -qr .cache/release-first .cache/release-second" in workflow


def test_missing_file_payload_fails_cleanly_and_preserves_output_absence(tmp_path, monkeypatch):
    source, output = tmp_path / "source.tar.gz", tmp_path / "new.tar.gz"
    _archive(source, 100)
    monkeypatch.setattr(tarfile.TarFile, "extractfile", lambda self, member: None)
    with pytest.raises(ValueError, match="Missing file payload"):
        normalize_sdist(source, output, 42)
    assert not output.exists()
    assert not list(tmp_path.glob(".sdist-*.tmp"))
