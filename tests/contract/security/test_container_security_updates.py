"""Pinned base images still need their available security updates at build time."""

from pathlib import Path


def test_container_updates_python_installer_and_os_packages():
    text = (Path(__file__).resolve().parents[3] / "Dockerfile").read_text()
    assert "python -m pip install --no-cache-dir --upgrade pip" in text
    assert "apt-get upgrade -y --no-install-recommends" in text

    assert "python -m pip uninstall -y pip" in text
    assert text.index("python -m pip uninstall -y pip") > text.index("python -m playwright install")
