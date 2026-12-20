#!/usr/bin/env python3
"""Run the full offline suite on installed CPython interpreters, not emulation."""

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


def main() -> int:
    uv = shutil.which("uv") or str(Path(sys.executable).parent / "uv")
    versions = ["3.11", "3.12", "3.13", "3.14"]
    # The full integration/chaos suite saturates CPU and shared disk under parallel interpreters.
    # Run sequentially so a slow suite yields a meaningful result instead of a resource-contention timeout.
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        results = list(pool.map(lambda v: run_version_suite(v, uv), versions))
    (ROOT / ".cache/python-matrix/python-matrix.json").write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
