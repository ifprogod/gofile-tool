"""Release packages must be portable, bounded and free of development debris."""

import io
import tarfile
import zipfile

import pytest

from tools.quality.check_release_artifacts import check_archive, main


def wheel(path, extra=None, omit=None):
    files = {
        "gofile_tool/schema.json": b"{}",
        "gofile_tool/py.typed": b"",
        "gofile_tool-0.2.2.dist-info/METADATA": b"Name: gofile-tool\nVersion: 0.2.2\n",
        "gofile_tool-0.2.2.dist-info/licenses/LICENSE": b"Apache",
        "gofile_tool-0.2.2.dist-info/licenses/NOTICE": b"Notice",
        "gofile_tool-0.2.2.dist-info/licenses/LICENSES/MIT-original.txt": b"MIT",
    }
    if omit:
        files.pop(omit)
    files.update(extra or {})
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def source(path):
    with tarfile.open(path, "w:gz") as archive:
        for name in (
            "pyproject.toml",
            "schema.json",
            "py.typed",
            "LICENSE",
            "NOTICE",
            "MIT-original.txt",
        ):
            data = b"test"
            member = tarfile.TarInfo("gofile_tool-0.2.2/" + name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))


def test_valid_archives_and_cli(tmp_path, capsys):
    wheel(tmp_path / "package.whl")
    source(tmp_path / "package.tar.gz")
    assert main(["--artifacts", str(tmp_path)]) == 0
    assert '"ok": true' in capsys.readouterr().out
    assert check_archive(tmp_path / "package.whl")["members"] == 6


@pytest.mark.parametrize(
    "name",
    [
        "../escape",
        "/absolute",
        "C:/absolute",
        "folder\\file",
        ".git/config",
        ".cache/test",
        "pkg/__pycache__/x.pyc",
        "pkg/.env.production",
        "owner.token",
        "reports/log.txt",
        "AUDIT_REPORT.md",
    ],
)
def test_rejects_debris_and_unsafe_names(tmp_path, name):
    path = tmp_path / "package.whl"
    wheel(path, {name: b"x"})
    with pytest.raises(ValueError):
        check_archive(path)


def test_missing_resource_and_limits(tmp_path):
    path = tmp_path / "package.whl"
    wheel(path, omit="gofile_tool/py.typed")
    with pytest.raises(ValueError, match="Missing"):
        check_archive(path)
    wheel(path)
    with pytest.raises(ValueError, match="size limit"):
        check_archive(path, max_bytes=1)
    wheel(path, {"payload": b"x" * 10000})
    # Compressed size and declared expanded size are independently bounded.
    with pytest.raises(ValueError):
        check_archive(path, max_bytes=5000)


def test_symlink_duplicates_and_empty_directory(tmp_path, capsys):
    assert main(["--artifacts", str(tmp_path)]) == 1
    capsys.readouterr()
    path = tmp_path / "package.whl"
    wheel(path)
    linked = tmp_path / "link.whl"
    linked.symlink_to(path)
    with pytest.raises(ValueError, match="non-symlink"):
        check_archive(linked)
    with zipfile.ZipFile(path, "a") as archive:
        link = zipfile.ZipInfo("link")
        link.external_attr = 0o120777 << 16
        archive.writestr(link, "target")
    with pytest.raises(ValueError, match="Unsafe"):
        check_archive(path)
    wheel(path)
    with pytest.warns(UserWarning):
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("gofile_tool/py.typed", b"")
    with pytest.raises(ValueError, match="duplicate"):
        check_archive(path)
