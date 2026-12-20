"""Cyclomatic-complexity ratchet for ``src/gofile_tool``.

The gate fails when any tracked metric rises above the recorded baseline, so
the project's complexity debt can only shrink. Baseline measured with
``radon cc src/gofile_tool -j -a`` (radon 6.0.1, 2026-12-20; every radon block
counts — functions, methods and classes):

- ``CC >= 11``: 166
- ``CC >= 21``: 9
- ``CC >= 31``: 1
- worst function: 62 (``_execute_upload``)

Run via ``python tools/dev.py complexity`` (part of ``check``).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TARGET = "src/gofile_tool"

BASELINE: dict[str, int] = {
    "cc_ge_11": 166,
    "cc_ge_21": 9,
    "cc_ge_31": 1,
    "max_cc": 62,
}


def current_metrics(complexities: list[int]) -> dict[str, int]:
    """Reduce a list of per-block complexity scores to the tracked metrics."""
    if not complexities:
        raise ValueError("no complexity records collected")
    return {
        "cc_ge_11": sum(1 for value in complexities if value >= 11),
        "cc_ge_21": sum(1 for value in complexities if value >= 21),
        "cc_ge_31": sum(1 for value in complexities if value >= 31),
        "max_cc": max(complexities),
    }


def evaluate(
    complexities: list[int], baseline: dict[str, int] | None = None
) -> tuple[bool, dict[str, tuple[int, int]]]:
    """Return ``(ok, {metric: (current, baseline)})`` for the ratchet check."""
    limits = BASELINE if baseline is None else baseline
    current = current_metrics(complexities)
    detail = {name: (current[name], limits[name]) for name in limits}
    ok = all(current[name] <= limits[name] for name in limits)
    return ok, detail


def collect_complexities() -> list[int]:
    """Run radon over the runtime package and return every block's CC score."""
    result = subprocess.run(
        [sys.executable, "-m", "radon", "cc", TARGET, "-j", "-a"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        shell=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"radon cc failed: {result.stderr.strip()}")
    payload: Any = json.loads(result.stdout)
    blocks: list[dict[str, Any]] = []
    if isinstance(payload, dict):
        for items in payload.values():
            blocks.extend(items)
    else:
        blocks = list(payload)
    return [int(block["complexity"]) for block in blocks]


def main(argv: list[str] | None = None) -> int:
    """Entry point used by ``python tools/dev.py complexity``."""
    del argv  # no flags; the ratchet is intentionally configuration-free
    complexities = collect_complexities()
    ok, detail = evaluate(complexities)
    print(f"complexity ratchet over {len(complexities)} blocks in {TARGET}:")
    for name, (current, limit) in detail.items():
        status = "ok" if current <= limit else "OVER"
        print(f"  {name}: {current} (baseline {limit}) [{status}]")
    if not ok:
        print("complexity ratchet failed: refactor the functions above the baseline")
        return 1
    print("complexity ratchet passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
