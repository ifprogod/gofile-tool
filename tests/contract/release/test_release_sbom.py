"""The release workflow produces an SBOM for the isolated runtime resolution."""

from pathlib import Path


def test_release_workflow_builds_and_uploads_runtime_sbom():
    root = Path(__file__).resolve().parents[3]
    workflow = (root / ".github/workflows/release-check.yml").read_text(encoding="utf-8")
    assert "cyclonedx-bom==8.0.1" in workflow
    assert "python -m venv .cache/sbom-env" in workflow
    assert ".cache/sbom-env/bin/python -m pip install dist/*.whl" in workflow
    assert "cyclonedx-py environment .cache/sbom-env" in workflow
    assert "release-sbom.cdx.json" in workflow
    assert "sha256sum dist/* release-sbom.cdx.json" in workflow
