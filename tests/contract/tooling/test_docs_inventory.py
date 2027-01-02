"""The docs must state the numbers and the inventory the tree actually has.

Three failures this gate exists for, all of them found by hand in round 18:

* `TEST_BADGE_TOTAL` and the four badges that copy it drifted one release behind the suite
  (`3747` against `3754` collected). `check_site_stats.py` compares the badges with the constant,
  so the constant itself had no check.
* `docs/development/workspace.md` listed nine of the ten workflows on disk and omitted five
  `tools/quality/` scripts, so a new contributor reading the map could not find `pr-agent.yml` or
  `check_site_stats.py`.
* `docs/README.md` linked every guide except `guides/cookbook.md`.

Each check reads the page instead of trusting it, so a new workflow, tool or guide that nobody
documents fails here rather than in review.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs"

_WORKFLOW = re.compile(r"`([A-Za-z0-9_.-]+\.ya?ml)`")
_TOOL = re.compile(r"`([A-Za-z0-9_]+\.py)`")
_LINK = re.compile(r"\]\(([^)\s]+\.md)(?:#[^)]*)?\)")
_COLLECTED = re.compile(r"(\d+) tests? collected")


def _collected_count() -> int:
    """Count the tests pytest would collect, without running any of them."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    match = _COLLECTED.search(proc.stdout)
    assert proc.returncode == 0 and match, proc.stdout[-4000:] + proc.stderr[-2000:]
    return int(match.group(1))


def test_test_badge_total_matches_collection() -> None:
    from tools.quality.check_site_stats import TEST_BADGE_TOTAL

    collected = _collected_count()
    assert TEST_BADGE_TOTAL == collected, (
        f"TEST_BADGE_TOTAL is {TEST_BADGE_TOTAL} but pytest collects {collected}; "
        "update the constant and the four badges (docs/index.md, docs/index.vi.md, "
        "web/src/landing/index.{en,vi}.mdx) in the same commit"
    )


def test_workspace_map_lists_every_workflow_and_quality_tool() -> None:
    workflows = {p.name for p in (ROOT / ".github" / "workflows").glob("*.yml")}
    workflows |= {p.name for p in (ROOT / ".github" / "workflows").glob("*.yaml")}
    tools = {p.name for p in (ROOT / "tools" / "quality").glob("*.py") if p.name != "__init__.py"}
    assert workflows and tools

    for page in ("docs/development/workspace.md", "docs/development/workspace.vi.md"):
        text = (ROOT / page).read_text(encoding="utf-8")
        named_workflows = set(_WORKFLOW.findall(text))
        named_tools = set(_TOOL.findall(text))
        missing_workflows = sorted(workflows - named_workflows)
        missing_tools = sorted(tools - named_tools)
        assert not missing_workflows, f"{page} does not name the workflows: {missing_workflows}"
        assert not missing_tools, f"{page} does not name the quality tools: {missing_tools}"
        # The reverse direction catches a rename that left the old name behind.
        stale = sorted(name for name in named_workflows if name not in workflows)
        assert not stale, f"{page} names workflows that do not exist: {stale}"


def test_docs_index_links_every_user_guide() -> None:
    guides = sorted(p.name for p in (DOCS / "guides").glob("*.md") if not p.name.endswith(".vi.md"))
    assert guides

    english = (DOCS / "README.md").read_text(encoding="utf-8")
    vietnamese = (DOCS / "README.vi.md").read_text(encoding="utf-8")
    linked_en = {Path(target).name for target in _LINK.findall(english)}
    linked_vi = {Path(target).name for target in _LINK.findall(vietnamese)}

    missing_en = sorted(name for name in guides if name not in linked_en)
    missing_vi = sorted(name for name in guides if name.replace(".md", ".vi.md") not in linked_vi)
    assert not missing_en, f"docs/README.md does not link the guides: {missing_en}"
    assert not missing_vi, f"docs/README.vi.md does not link the guides: {missing_vi}"
