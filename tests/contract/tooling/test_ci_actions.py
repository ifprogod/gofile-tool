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
