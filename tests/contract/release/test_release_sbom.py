"""The release workflow produces an SBOM for the isolated runtime resolution."""

from pathlib import Path


def test_release_workflow_builds_and_uploads_runtime_sbom():
    root = Path(__file__).resolve().parents[3]
    workflow = (root / ".github/workflows/release.yml").read_text(encoding="utf-8")
    # Track the version pinned in the release constraints so future bumps only
    # need the workflow line and this test follows automatically.
    pins = [
        line.split("==", 1)[1]
        for line in (root / "constraints/release-py313-linux.in")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.startswith("cyclonedx-bom==")
    ]
    assert pins, "cyclonedx-bom pin missing from constraints/release-py313-linux.in"
    assert f"cyclonedx-bom=={pins[0]}" in workflow
    assert "python -m venv .cache/sbom-env" in workflow
    assert ".cache/sbom-env/bin/python -m pip install dist/*.whl" in workflow
    assert "cyclonedx-py environment .cache/sbom-env" in workflow
    assert "release-sbom.cdx.json" in workflow
    # The SBOM is checksummed next to the distributions in the flat release directory.
    assert "cp dist/* release-sbom.cdx.json PROVENANCE.json release/" in workflow
    assert "(cd release && sha256sum * > SHA256SUMS)" in workflow
