"""Small real loopback test for the bounded synthetic streaming benchmark."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "linux",
    reason="loopback benchmark harness and its timeouts are validated on Linux only",
)


def test_streaming_benchmark_uses_separate_fixture_and_verifies(tmp_path):
    root = Path(__file__).resolve().parents[2]
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.quality.benchmark_streaming",
            "--bytes",
            "2097153",
            "--repetitions",
            "2",
            "--segments",
            "2",
            "--work-root",
            str(tmp_path),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    report = json.loads(process.stdout)
    assert report["scope"] == "loopback synthetic data; separate fixture process"
    assert report["bytes_per_transfer"] == 2097153
    assert report["segments"] == 2
    assert report["transfers"] == 2
    assert report["sha256_verified"] is True
    assert report["provider_md5_verified"] is True
    assert not list(tmp_path.iterdir())


def test_streaming_benchmark_supports_cprofile_module_invocation(tmp_path):
    root = Path(__file__).resolve().parents[2]
    profile = tmp_path / "profile.pstats"
    work = tmp_path / "work"
    work.mkdir()
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "cProfile",
            "-o",
            str(profile),
            "-m",
            "tools.quality.benchmark_streaming",
            "--bytes",
            "1048577",
            "--work-root",
            str(work),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert process.returncode == 0, process.stderr
    report = json.loads(process.stdout)
    assert report["sha256_verified"] is True
    assert report["provider_md5_verified"] is True
    assert report["transfers"] == 1
    assert not list(work.iterdir())
    import pstats

    stats = pstats.Stats(str(profile))
    assert stats.total_calls > 0
