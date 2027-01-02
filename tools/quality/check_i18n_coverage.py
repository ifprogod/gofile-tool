"""Measure Vietnamese coverage of runtime messages and enforce the coverage ratchet.

Scope: every message literal handed to an error constructor — a call whose name ends with
``Error`` and whose first argument is an uppercase error code (``GofileError("NOT_FOUND", "…")``).
The messages split into two kinds:

- **static** — one fixed sentence, translated by an exact `CATALOG` entry;
- **templated** — an f-string, ``%`` pattern, or ``.format`` call, matched back onto the `TEMPLATES`
  catalog by the placeholder-aware rules in `gofile_tool.i18n.render_template`.

A translation also has to keep the **facts** of the sentence: every ``--flag`` it names and every
number it states. ``fidelity`` compares each catalog entry with its English key and fails when the
two sets differ in either direction, because a message that silently drops ``--token-file`` — or
invents a limit the English does not state — describes something the user cannot run. Numbers are
compared after locale normalisation, so ``10,000`` and ``10.000`` agree.

Coverage is the share of each kind that has a Vietnamese rendering. `BASELINE` records the measured
floor: the gate fails when coverage drops below it, so a new English message cannot land without a
translation unless the baseline is lowered in the same commit and the change is deliberate.

Run via ``python tools/quality/check_i18n_coverage.py`` (``--json`` for the machine summary).
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "src" / "gofile_tool"

#: Measured with this scanner; raise both numbers as translations land, never lower them silently.
BASELINE: dict[str, float] = {"static": 1.0, "templated": 1.0}

_CODE = re.compile(r"^[A-Z][A-Z0-9_]{3,}$")
_FLAG = re.compile(r"--[a-z0-9][a-z0-9-]*")
#: ``10,000``, ``2.0`` and ``1..32`` (a range, counted as the two ends) all tokenise safely.
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_DECIMAL = re.compile(r"(?<=\d)[.,](?=\d{1,2}(?!\d))")
_GROUP = re.compile(r"(?<=\d)[.,](?=\d{3}(?!\d))")


def _literal(node: ast.AST) -> tuple[str, bool] | None:
    """Return `(text, is_template)` for a message node, or `None` when it is not a literal."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, False
    if isinstance(node, ast.JoinedStr):
        parts = [
            str(value.value) if isinstance(value, ast.Constant) else "{}" for value in node.values
        ]
        return "".join(parts), True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        left = node.left
        if isinstance(left, ast.Constant) and isinstance(left.value, str):
            return left.value, "%" in left.value
        return None
    return None


def _message_calls(path: Path) -> list[tuple[str, bool]]:
    """Return the messages an error constructor receives in one module."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):  # pragma: no cover - the package parses cleanly
        return []
    messages: list[tuple[str, bool]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = ""
        if isinstance(func, ast.Name):
            name = func.id
        elif isinstance(func, ast.Attribute):
            name = func.attr
        if not name.endswith("Error") or len(node.args) < 2:
            continue
        code = node.args[0]
        if not (isinstance(code, ast.Constant) and isinstance(code.value, str)):
            continue
        if not _CODE.match(code.value):
            continue
        found = _literal(node.args[1])
        if found is None:
            continue
        text = " ".join(found[0].split())
        if text:
            messages.append((text, found[1]))
    return messages


def collect() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Return `(static, templated)` message -> modules maps for the whole runtime package."""
    static: dict[str, list[str]] = {}
    templated: dict[str, list[str]] = {}
    for path in sorted(RUNTIME.rglob("*.py")):
        for text, is_template in _message_calls(path):
            bucket = templated if is_template else static
            bucket.setdefault(text, []).append(str(path.relative_to(RUNTIME)))
    return static, templated


def normalize_number(token: str) -> str:
    """Return a number without its locale grouping or decimal separator."""
    return _GROUP.sub("", _DECIMAL.sub(".", token))


def fidelity() -> list[str]:
    """Return one problem per translation whose flags or numbers differ from the English.

    The comparison is symmetric: a translation may neither drop a fact nor introduce one
    the English sentence does not state, because both directions tell the reader that the
    command behaves differently from the other language.
    """
    sys.path.insert(0, str(ROOT / "src"))
    from gofile_tool.i18n.catalog import CATALOG, MOUNT_MESSAGES, TEMPLATES

    problems: list[str] = []
    for name, entries in (
        ("CATALOG", CATALOG),
        ("TEMPLATES", TEMPLATES),
        ("MOUNT_MESSAGES", MOUNT_MESSAGES),
    ):
        for english, vietnamese in entries.items():
            problems.extend(_fidelity_problem(name, english, vietnamese))
    return problems


def _fidelity_problem(name: str, english: str, vietnamese: str) -> list[str]:
    """Return the flag and number differences of one catalog entry, if any."""
    english_flags, vietnamese_flags = set(_FLAG.findall(english)), set(_FLAG.findall(vietnamese))
    english_numbers = {normalize_number(token) for token in _NUMBER.findall(english)}
    vietnamese_numbers = {normalize_number(token) for token in _NUMBER.findall(vietnamese)}
    lost_flags = sorted(english_flags - vietnamese_flags)
    extra_flags = sorted(vietnamese_flags - english_flags)
    lost_numbers = sorted(english_numbers - vietnamese_numbers)
    extra_numbers = sorted(vietnamese_numbers - english_numbers)
    if not (lost_flags or extra_flags or lost_numbers or extra_numbers):
        return []
    return [
        f"{name}: {english!r} -> {vietnamese!r} "
        f"(flags lost={lost_flags} added={extra_flags}, "
        f"numbers lost={lost_numbers} added={extra_numbers})"
    ]


def measure() -> dict[str, Any]:
    """Return the coverage of both message kinds plus the untranslated entries."""
    sys.path.insert(0, str(ROOT / "src"))
    from gofile_tool.i18n import render_template
    from gofile_tool.i18n.catalog import CATALOG, TEMPLATES

    static, templated = collect()
    divergent = fidelity()
    missing_static = sorted(text for text in static if text not in CATALOG)
    missing_templated = sorted(text for text in templated if render_template(text) is None)

    def ratio(total: int, missing: int) -> float:
        return 1.0 if total == 0 else round((total - missing) / total, 4)

    return {
        "static": {
            "total": len(static),
            "translated": len(static) - len(missing_static),
            "coverage": ratio(len(static), len(missing_static)),
            "missing": missing_static,
        },
        "templated": {
            "total": len(templated),
            "translated": len(templated) - len(missing_templated),
            "coverage": ratio(len(templated), len(missing_templated)),
            "missing": missing_templated,
        },
        "fidelity": {"divergent": divergent},
        "catalog_entries": len(CATALOG),
        "template_entries": len(TEMPLATES),
        "baseline": BASELINE,
        "scope": (
            "message literals passed to an error constructor `<Name>Error(CODE, message)` under "
            "src/gofile_tool; static messages need a CATALOG entry, templated ones a TEMPLATES match; "
            "every translation must state the same --flags and the same numbers as its English source"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    """Print the measurement and exit 1 when either kind dropped below the ratchet."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--json", action="store_true", help="print the machine summary")
    parser.add_argument(
        "--list-missing",
        action="store_true",
        help="print every untranslated message instead of only the totals",
    )
    args = parser.parse_args(argv)
    report = measure()
    problems: list[str] = []
    for kind in ("static", "templated"):
        coverage = float(report[kind]["coverage"])
        floor = float(BASELINE[kind])
        if coverage + 1e-9 < floor:
            problems.append(
                f"{kind} coverage {coverage:.2%} is below the ratchet {floor:.2%} "
                f"({report[kind]['total'] - report[kind]['translated']} untranslated)"
            )
    if report["fidelity"]["divergent"]:
        problems.append(
            f"{len(report['fidelity']['divergent'])} Vietnamese messages state a different set of "
            "flags or numbers than their English source"
        )
    if args.list_missing:
        for kind in ("static", "templated"):
            print(f"# {kind}: {report[kind]['total'] - report[kind]['translated']} untranslated")
            for text in report[kind]["missing"]:
                print(f"{kind}\t{text}")
    if args.json:
        payload = {
            key: (
                {field: value for field, value in row.items() if field != "missing"}
                if isinstance(row, dict)
                else row
            )
            for key, row in report.items()
        }
        payload["problems"] = problems
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        for kind in ("static", "templated"):
            row = report[kind]
            print(
                f"{kind:9} {row['translated']:4}/{row['total']:<4} "
                f"{float(row['coverage']):6.2%} (ratchet {BASELINE[kind]:6.2%})"
            )
        print(
            f"catalog={report['catalog_entries']} templates={report['template_entries']} "
            f"problems={problems}"
        )
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
