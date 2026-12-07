"""Canonical release sdist keeps payloads while normalizing archive metadata."""

import gzip
import io
import tarfile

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

    root = Path(__file__).resolve().parents[2]
    workflow = (root / ".github/workflows/release-check.yml").read_text(encoding="utf-8")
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
