"""Post-upload sampling: re-download a deterministic subset and compare hashes.

`verified_remote` trusts the server's view of what it stored; this pass re-fetches a
seeded random sample as raw bytes and compares SHA-256 against the hash the upload
produced, catching rare storage corruption that server-side verification misses.
"""

from __future__ import annotations

import hashlib
import random
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from gofile_tool.errors import GofileError


class _SampleClient(Protocol):
    def download(self, code: str, outdir: Any, **kwargs: Any) -> list[dict[str, Any]]:
        """Download one content id into `outdir` and return one record per file."""
        ...


def select_sample(count: int, percent: float, seed: int) -> list[int]:
    """Return sorted indices to re-check; reject percentages outside 0..100."""
    if percent < 0 or percent > 100:
        raise GofileError("INVALID_INPUT", "--verify-sample must be between 0 and 100")
    if percent == 0 or count <= 0:
        return []
    chosen = min(count, max(1, round(count * percent / 100)))
    # Seeded stdlib PRNG for reproducible sampling, not cryptography.
    return sorted(random.Random(seed).sample(range(count), chosen))  # nosec B311


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_hash(client: _SampleClient, file_id: str) -> tuple[str | None, str]:
    """Re-download `file_id` into a fresh temp dir; return (sha256, error_reason)."""
    with tempfile.TemporaryDirectory(prefix="gft-verify-sample-") as tmp:
        try:
            files = client.download(file_id, tmp, workers=1, verify=False)
        except GofileError as error:
            return None, f"download failed: {error.code}"
        if len(files) != 1:
            return None, f"expected exactly one downloaded file, got {len(files)}"
        record = files[0]
        if not record.get("ok"):
            return None, "download reported failure"
        target = record.get("path")
        if not target:
            return None, "download record has no local path"
        try:
            return _sha256_file(Path(str(target))), ""
        except OSError as error:
            return None, f"cannot read downloaded file: {error.__class__.__name__}"


def _expected_hash(record: Mapping[str, Any], source_root: str | None) -> str | None:
    recorded = record.get("sha256")
    if isinstance(recorded, str) and recorded:
        return recorded
    name = record.get("file")
    if not isinstance(name, str) or not name:
        return None
    path = Path(name)
    if not path.is_absolute() and source_root:
        path = Path(source_root) / path
    try:
        return _sha256_file(path)
    except OSError:
        return None


def verify_sampled_upload(
    client: _SampleClient,
    records: Sequence[Mapping[str, Any]],
    *,
    percent: float,
    seed: int = 0,
    retries: int = 1,
    source_root: str | None = None,
) -> dict[str, Any]:
    """Re-download a seeded sample of `records` and compare SHA-256 hashes.

    Returns the `verify_sample` report; `mismatch` lists entries that still differ
    after `retries` extra attempts (a transient network bad read gets one more try).
    """
    indices = select_sample(len(records), percent, seed)
    mismatches: list[dict[str, Any]] = []
    retried = 0
    for index in indices:
        record = records[index]
        expected = _expected_hash(record, source_root)
        file_id = record.get("file_id")
        entry: dict[str, Any] = {
            "file": record.get("file"),
            "file_id": file_id,
            "expected": expected,
            "actual": None,
        }
        if not isinstance(file_id, str) or not file_id:
            entry["reason"] = "record has no file_id"
            mismatches.append(entry)
            continue
        if expected is None:
            entry["reason"] = "no expected hash available"
            mismatches.append(entry)
            continue
        actual: str | None = None
        reason = ""
        for attempt in range(retries + 1):
            if attempt:
                retried += 1
            actual, reason = _download_hash(client, file_id)
            if actual is not None and actual == expected:
                break
        entry["actual"] = actual
        if actual != expected:
            entry["reason"] = reason or "hash mismatch after re-download"
            mismatches.append(entry)
    return {
        "percent": percent,
        "seed": seed,
        "sampled": len(indices),
        "ok": len(indices) - len(mismatches),
        "mismatch": mismatches,
        "retried": retried,
    }
