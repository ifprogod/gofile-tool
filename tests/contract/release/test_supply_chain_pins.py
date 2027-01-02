"""Release configuration must use immutable action and base image references."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_github_actions_are_pinned_to_full_commit_hashes():
    workflow_dir = ROOT / ".github" / "workflows"
    refs = []
    for path in sorted(workflow_dir.glob("*.yml")):
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(r"\s*-?\s*uses:\s*([^\s#]+)", line)
            if match:
                refs.append((path.name, match.group(1)))
    assert refs, "No action references were found"
    # The path part may contain a subdirectory: `github/codeql-action/upload-sarif@<sha>` is one
    # action, and the third segment is part of the reference, not a tag.
    for filename, ref in refs:
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref), (filename, ref)


def test_docker_base_is_pinned_to_sha256():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    image = next(line for line in text.splitlines() if line.startswith("FROM "))
    assert re.fullmatch(r"FROM python:3\.13-slim@sha256:[0-9a-f]{64}", image)


def test_docker_offline_upload_plan_disables_network():
    workflow = (ROOT / ".github" / "workflows" / "docker-validation.yml").read_text(
        encoding="utf-8"
    )
    step = workflow.split("- name: Non-root read-only offline upload plan", 1)[1].split(
        "\n      - ", 1
    )[0]
    assert re.search(r"\bdocker\s+run\b", step)
    assert re.search(r"--network(?:=|\s+)none\b", step)
