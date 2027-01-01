"""Offline Markdown targets, anchors and Python/JSON syntax; not live validation.

The gate reads every Markdown file in the repository and checks what a reader would hit first:
an internal link that points at a missing file, an anchor that no heading provides, a fenced
Bash block that does not parse, a `gft` invocation the real parser would reject, a Python or JSON
sample that does not compile. The primitives live in `tools/quality/doc_rules.py`.

It never opens a socket: a link to an external host is syntax-checked and left alone, and the
deployed-site crawl (`check_links.py`) is what fetches targets. `--root` points the gate at
another checkout, which is how the contract tests exercise it against fixture trees.

Exit codes: `0` clean, `1` at least one violation, printed with `path:line` and the reason.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

# Direct execution (``python tools/quality/check_docs.py``) does not put the
# repository root on sys.path; package imports already have it.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.quality.doc_rules import _EXCLUDED, _FENCE, _IMAGE, _LINK, _anchors, _shell


def check(root: Path, *, bash_syntax: bool = False) -> dict[str, Any]:
    root = root.resolve()
    issues: list[str] = []
    files = sorted(
        p for p in root.rglob("*.md") if not (_EXCLUDED & set(p.relative_to(root).parts))
    )
    links = blocks = parsed = external = shell_blocks = 0
    for path in files:
        text = path.read_text(encoding="utf-8")
        label = str(path.relative_to(root))
        active: tuple[str, str, int] | None = None
        body: list[str] = []
        prose: list[str] = []
        for number, line in enumerate(text.splitlines(), 1):
            fence = _FENCE.match(line)
            if active:
                if (
                    fence
                    and not fence[2]
                    and fence[1][0] == active[0][0]
                    and len(fence[1]) >= len(active[0])
                ):
                    blocks += 1
                    language = active[1].lower()
                    snippet = "\n".join(body)
                    try:
                        if language in {"python", "py"}:
                            ast.parse(snippet)
                            parsed += 1
                        elif language in {"bash", "sh", "shell"}:
                            shell_blocks += 1
                            issues.extend(
                                f"{label}:{active[2]}: {issue}"
                                for issue in _shell(snippet, bash_syntax)
                            )
                        elif language == "json":
                            json.loads(snippet)
                            parsed += 1
                    except (SyntaxError, ValueError) as exc:
                        issues.append(f"{label}:{active[2]}: {language} syntax: {exc}")
                    active = None
                else:
                    body.append(line)
            elif fence:
                active = (fence[1], fence[2], number)
                body = []
            else:
                prose.append(line)
        if active:
            issues.append(f"{label}:{active[2]}: unclosed code fence")
        text_links = "\n".join(prose)
        targets = _IMAGE.findall(text_links) + _LINK.findall(_IMAGE.sub("image", text_links))
        for target in targets:
            if not target.strip():
                issues.append(f"{label}: empty link target")
                continue
            target = target.split()[0].strip("<>")
            url = urlsplit(target)
            if url.scheme or url.netloc:
                external += 1
                continue
            links += 1
            destination = (path.parent / unquote(url.path)).resolve() if url.path else path
            if root != destination and root not in destination.parents:
                issues.append(f"{label}: local path escapes documentation root: {target}")
            elif not destination.exists() and destination.suffix.lower() == ".md":
                # i18n suffix structure: a neutral link
                # like `faq.md` resolves to `faq.md` / `faq.vi.md` on the
                # site — accept the language variant the same way.
                variant = next(
                    (
                        candidate
                        for candidate in (
                            destination.with_name(destination.stem + ".md"),
                            destination.with_name(destination.stem + ".vi.md"),
                        )
                        if candidate.is_file()
                    ),
                    None,
                )
                if variant is None:
                    issues.append(f"{label}: missing local target: {target}")
                else:
                    destination = variant
                    if url.fragment and unquote(url.fragment) not in _anchors(
                        destination.read_text(encoding="utf-8")
                    ):
                        issues.append(f"{label}: missing local anchor: {target}")
            elif not destination.exists():
                issues.append(f"{label}: missing local target: {target}")
            elif url.fragment and destination.suffix.lower() == ".md":
                if unquote(url.fragment) not in _anchors(destination.read_text(encoding="utf-8")):
                    issues.append(f"{label}: missing local anchor: {target}")
    # `web/scripts/sync-docs.mjs` copies these machine-readable files from
    # `docs/` into `web/public/` at build time, so a committed mirror that has
    # drifted ships stale bytes until the next build. Keep them byte-identical.
    for name in ("llms.txt", "robots.txt"):
        source = root / "docs" / name
        mirror = root / "web" / "public" / name
        if source.is_file() and mirror.is_file() and source.read_bytes() != mirror.read_bytes():
            issues.append(f"web/public/{name}: stale copy of docs/{name}")
    return {
        "files": len(files),
        "blocks": blocks,
        "shell_blocks_cli_grammar": shell_blocks,
        "bash_syntax_checked": bash_syntax,
        "parsed_python_json_blocks": parsed,
        "local_links": links,
        "external_links_not_requested": external,
        "issues": issues,
        "scope": "offline Python/JSON/bash syntax, CLI grammar, targets and Markdown ATX anchors; no runtime/live claims",
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    result = check(args.root, bash_syntax=True)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
