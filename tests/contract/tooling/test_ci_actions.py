"""Keep third-party Actions pinned to reviewed full commits."""

import re
from pathlib import Path


def test_workflows_use_reviewed_action_versions():
    expected = {
        "checkout": "3d3c42e5aac5ba805825da76410c181273ba90b1",
        "download-artifact": "9000827ccba6bdab643e8b6fd33ac0654aef8333",
        "setup-python": "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
        "upload-artifact": "cf430e030ddbb5b0abf93d22962f4752f3646cd9",
    }
    workflows = Path(__file__).resolve().parents[3] / ".github" / "workflows"
    found = set()
    for file in workflows.glob("*.yml"):
        for action, ref in re.findall(r"uses:\s*actions/([\w-]+)@([^\s#]+)", file.read_text()):
            if action in expected:
                found.add(action)
                assert ref == expected[action], (file.name, action, ref)
    assert found == set(expected)


def _workflow_texts():
    workflows = Path(__file__).resolve().parents[3] / ".github" / "workflows"
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(workflows.glob("*.yml"))}


def _step_blocks(text, needle="uses: actions/checkout@"):
    """Yield (line number, block text) for each `- ` step whose `uses:` line contains `needle`."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if needle not in line:
            continue
        block = [line]
        for follow in lines[index + 1 :]:
            if follow.lstrip().startswith("- "):
                break
            block.append(follow)
        yield index + 1, "\n".join(block)


def test_checkout_steps_do_not_persist_credentials():
    """`GITHUB_TOKEN` must not survive in `.git/config` where an artifact can pick it up.

    zizmor's `artipacked` audit found ten of these on the first run; this test is the local copy of
    that rule so a new workflow cannot reintroduce it without CI noticing. A step that genuinely needs
    the credential can opt out with the same `zizmor: ignore[artipacked]` marker zizmor reads.
    """
    offenders = []
    for name, text in _workflow_texts().items():
        for line_number, block in _step_blocks(text):
            if "persist-credentials: false" in block:
                continue
            if "zizmor: ignore[artipacked]" in block:
                continue
            offenders.append(f"{name}:{line_number}")
    assert offenders == [], (
        "actions/checkout without `persist-credentials: false`: "
        + ", ".join(offenders)
        + " — add the setting, or annotate the step if it really needs the credential"
    )


def test_sarif_uploads_use_a_distinct_category():
    """Two SARIF uploads without a category overwrite each other in the Security tab."""
    problems = []
    for name, text in _workflow_texts().items():
        for line_number, block in _step_blocks(text, "upload-sarif@"):
            if "category:" not in block:
                problems.append(f"{name}:{line_number} upload-sarif without `category:`")
    assert problems == [], problems


def test_workflow_tokens_are_read_only_at_the_top_level():
    """Write scopes belong to the job that uses them, not to the whole workflow.

    Scorecard's `Token-Permissions` check reads the top-level `permissions:` block and scored this
    repository `0` for four workflows that granted the write scope to every job in the file —
    including the ones that only run tests. Moving each write scope onto the job that needs it keeps
    every job that does not need it at `contents: read`.
    """
    import yaml

    offenders = []
    for name, text in _workflow_texts().items():
        data = yaml.safe_load(text)
        top = data.get("permissions")
        if isinstance(top, dict) and any(value == "write" for value in top.values()):
            offenders.append(name)
    assert offenders == [], (
        "these workflows grant a write scope to every job; move it onto the job that needs it: "
        + ", ".join(sorted(offenders))
    )


def test_dependabot_cooldown_delays_every_ecosystem():
    """`zizmor`'s `dependabot-cooldown` audit wants a week, and it is otherwise easy to lose.

    A bump PR opened minutes after a release can pull a version that is yanked — or malicious —
    before anyone has looked at it. The cooldown lives in `.github/dependabot.yml`, which no
    workflow test read before the audit started reporting it.
    """
    import yaml

    root = Path(__file__).resolve().parents[3]
    config = yaml.safe_load((root / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    offenders = []
    for entry in config["updates"]:
        cooldown = entry.get("cooldown") or {}
        if int(cooldown.get("default-days") or 0) < 7:
            offenders.append(entry["package-ecosystem"])
    assert offenders == [], (
        "these Dependabot ecosystems do not delay bumps by at least 7 days: "
        + ", ".join(sorted(offenders))
    )
