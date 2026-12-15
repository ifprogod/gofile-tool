"""Exercise the benchmark through a real loopback fixture, not the remote service."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "linux",
    reason="loopback benchmark harness and its timeouts are validated on Linux only",
)


def test_benchmark_loopback_fixture():
    root = Path(__file__).resolve().parents[2]
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.quality.benchmark_local_download",
            "--multipliers",
            "1",
            "--repetitions",
            "1",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    report = json.loads(process.stdout)
    assert "loopback simulator" in report["scope"]
    result = report["results"][0]
    assert result["bytes"] == 131072
    assert result["sha256_verified"] is True
    assert result["median_seconds"] > 0
