"""Every workflow file opens with a name and a header that says what it does and when it runs.

The header is the only place a maintainer looks before re-running a failure at 2 a.m. A workflow
whose first comment is a stray note three hundred lines down forces the reader into the YAML.
This test keeps the shape uniform: `name:`, then a comment block, and that block must state the
trigger, because "why did this run" is the first question every failure raises.
"""

from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"


def test_every_workflow_has_a_header_that_names_its_trigger():
    problems = []
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        lines = workflow.read_text(encoding="utf-8").splitlines()
        if not lines or not lines[0].startswith("name: "):
            problems.append(f"{workflow.name}: first line must be `name: <workflow name>`")
            continue
        header = []
        for line in lines[1:]:
            if not line.startswith("#"):
                break
            header.append(line)
        text = "\n".join(header)
        if len(header) < 2:
            problems.append(
                f"{workflow.name}: needs at least two header comment lines after `name:`"
            )
        if "Trigger:" not in text:
            problems.append(f"{workflow.name}: header must contain a `# Trigger:` line")
    assert problems == []
