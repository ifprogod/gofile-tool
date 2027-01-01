#!/usr/bin/env python3
"""Run the full offline suite on installed CPython interpreters, not emulation.

Each requested version gets its own virtual environment under
`~/.cache/gft-python-matrix/<version>`, installed from this checkout with every extra, and the
suite runs there with `pytest -q`. That is a real interpreter run: no `sys.version_info` patch,
no skipped matrix. A version whose environment is missing fails loudly instead of being counted
as a pass.

Usage:

    python -m tools.quality.run_python_matrix                    # the supported matrix
    python -m tools.quality.run_python_matrix --versions 3.13    # one interpreter
    python -m tools.quality.run_python_matrix --output /tmp/m.json

Versions run one at a time on purpose: the integration and chaos suites saturate CPU and shared
disk, so parallel interpreters turn a real failure into a resource-contention timeout.

Exit codes: `0` every requested version passed, `1` at least one version failed or timed out,
`2` `uv` is not installed (the matrix cannot create environments without it).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import TypedDict

ROOT = Path(__file__).resolve().parents[2]


class MatrixResult(TypedDict, total=False):
    requested: str
    os: str
    simulation: bool
    ok: bool
    error: str
    returncode: int
    seconds: float
    log: str


def run_version_suite(version: str, uv: str) -> MatrixResult:
    start = time.monotonic()
    env = Path.home() / ".cache" / "gft-python-matrix" / version
    interpreter = version
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    log = ROOT / ".cache" / "python-matrix" / f"python-{version}.log"
    result: MatrixResult = {"requested": version, "os": sys.platform, "simulation": False}
    commands = [
        [uv, "venv", "--clear", "--python", interpreter, str(env)],
        [uv, "pip", "install", "--python", str(python), "-e", str(ROOT) + "[dev,all]"],
        [str(python), "--version"],
        [str(python), "-m", "pytest", "-q"],
    ]
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w") as f:
        for command in commands:
            f.write("$ " + " ".join(command) + "\n")
            f.flush()
            try:
                r = subprocess.run(
                    command, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, timeout=600
                )
            except subprocess.TimeoutExpired:
                result["ok"] = False
                result["error"] = "timeout"
                break
            if r.returncode:
                result["ok"] = False
                result["returncode"] = r.returncode
                break
        else:
            result["ok"] = True
    result["seconds"] = round(time.monotonic() - start, 2)
    result["log"] = str(log.relative_to(ROOT))
    return result


DEFAULT_VERSIONS = ["3.11", "3.12", "3.13", "3.14"]
DEFAULT_OUTPUT = ROOT / ".cache/python-matrix/python-matrix.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--versions",
        nargs="+",
        default=DEFAULT_VERSIONS,
        help="interpreter versions to run (default: the supported matrix, 3.11-3.14)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="where to write the JSON report (default: .cache/python-matrix/python-matrix.json)",
    )
    args = parser.parse_args(argv)

    uv = shutil.which("uv")
    if uv is None:
        print(
            "uv is not installed: the matrix creates one virtual environment per interpreter. "
            "Install it (https://docs.astral.sh/uv/) or run the hosted matrix instead.",
            file=sys.stderr,
        )
        return 2
    # One worker: the full integration/chaos suite saturates CPU and shared disk, so parallel
    # interpreters turn a real failure into a resource-contention timeout.
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        results = list(pool.map(lambda v: run_version_suite(v, uv), args.versions))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
