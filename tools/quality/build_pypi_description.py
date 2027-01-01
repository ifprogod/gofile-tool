#!/usr/bin/env python3
"""Build the standalone PyPI description and reject nonportable links.

The PyPI page cannot resolve a relative path, so every link in `docs/PYPI_OVERVIEW.md` must be
an absolute URL or a same-page `#anchor`, and every image must be reachable from the package
index. This script writes `docs/PYPI_DESCRIPTION.md` and fails on a link that would break there.

Run it without arguments to regenerate, or with `--check` to fail when the committed file is
stale (that is the form `tools/dev.py docs` runs, so a stale description cannot be merged).

Exit codes: `0` generated or already current, `1` `--check` found drift, or the overview contains
a link that cannot survive the PyPI renderer.
"""

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def render(source: str) -> str:
    def replace_link(match: re.Match[str]) -> str:
        label, target = match.groups()
        if target.startswith(("https://", "http://", "#", "mailto:")):
            return match.group(0)
        raise ValueError(f"PyPI links must be absolute URLs or local anchors: {target}")

    # Resolve the outer badge link first: the ordinary link expression consumes
    # the nested image and otherwise leaves its local outer target untouched.
    source = re.sub(r"\[(\!\[[^\]]*\]\([^)]+\))\]\(([^)]+)\)", replace_link, source)
    return re.sub(r"\[([^\]]+)\]\(([^)]+)\)", replace_link, source)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--check", action="store_true", help="fail if the generated description is stale"
    )
    args = parser.parse_args()
    output = ROOT / "docs/PYPI_DESCRIPTION.md"
    expected = render((ROOT / "docs/PYPI_OVERVIEW.md").read_text(encoding="utf-8"))
    if args.check:
        if not output.exists() or output.read_text(encoding="utf-8") != expected:
            parser.exit(1, "PyPI description is stale; run this script without --check.\n")
        print("Vietnamese PyPI description is current")
    else:
        output.write_text(expected, encoding="utf-8")
        print(output.relative_to(ROOT))


if __name__ == "__main__":
    main()
