import pytest

from gofile_tool import core
from gofile_tool.errors import GofileError


@pytest.mark.parametrize(
    "value", ["abc123", "https://gofile.io/d/abc123", "https://gofile.io/d/abc123/?x=y"]
)
def test_normalize(value):
    assert core.normalize_code(value) == "abc123"


@pytest.mark.parametrize(
    "value",
    [
        "",
        None,
        "../a",
        "https://evil.test/d/x",
        "https://gofile.io.evil.test/d/x",
        "http://gofile.io/d/x",
        "https://a@gofile.io/d/x",
        "https://gofile.io/x",
    ],
)
def test_invalid_code(value):
    with pytest.raises(GofileError):
        core.normalize_code(value)


@pytest.mark.parametrize(
    "name", ["../x", "/tmp/x", "..", "a\\b", "C:evil", "CON", "NUL.txt", "a.", "a\x00b"]
)
def test_unsafe_names(name, tmp_path):
    with pytest.raises(GofileError):
        core.safe_destination(tmp_path, {"name": name})


def test_symlink_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    try:
        (root / "folder").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Host does not permit symlink creation")
    with pytest.raises(GofileError):
        core.safe_destination(root, {"name": "x", "_parts": ["folder"]})


def test_traversal_download_returns_error(tmp_path, g, metadata):
    metadata["name"] = "../escaped"
    r = g._get_one(metadata, tmp_path / "out")
    assert not r["ok"]
    assert not (tmp_path / "escaped").exists()


@pytest.mark.parametrize(
    "url",
    [
        "http://store1.gofile.io/a",
        "https://evil.test/a",
        "https://store.gofile.io.evil.test/a",
        "https://user:pass@store1.gofile.io/a",
    ],
)
def test_untrusted_download(url):
    with pytest.raises(GofileError):
        core.trusted_download_url(url)


def test_duplicate_destinations(monkeypatch, g, tmp_path, metadata):
    monkeypatch.setattr(g, "walk", lambda *a, **k: [metadata, metadata])
    with pytest.raises(GofileError):
        g.download("abc", tmp_path)


def test_sidecar_collision(monkeypatch, g, tmp_path, metadata):
    other = {**metadata, "id": "other", "name": "test.bin.part"}
    monkeypatch.setattr(g, "walk", lambda *a, **k: [metadata, other])
    with pytest.raises(GofileError):
        g.download("abc", tmp_path)
