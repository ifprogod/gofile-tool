"""N-11 audit round: real `git lfs` custom-transfer integration (skipped without the binary).

Set `GFT_TEST_GIT_LFS` to a `git-lfs` executable to run these tests when the binary is
not on `PATH`.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
FOLDER_ID = "folder123"

AGENT = """#!{python}
import sys

sys.path.insert(0, {root!r})
from tests.support.lfs_agent import main

sys.exit(main(sys.argv[1:]))
"""


def _git_lfs_binary() -> Optional[str]:
    explicit = os.environ.get("GFT_TEST_GIT_LFS")
    if explicit:
        return explicit if Path(explicit).is_file() else None
    return shutil.which("git-lfs")


pytestmark = pytest.mark.skipif(
    _git_lfs_binary() is None or shutil.which("git") is None,
    reason="git-lfs binary is not installed",
)


def _environment(tmp_path: Path, git_lfs: str) -> dict[str, str]:
    env = dict(os.environ)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git-lfs").symlink_to(git_lfs)
    home = tmp_path / "home"
    home.mkdir()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["HOME"] = str(home)
    env["XDG_CONFIG_HOME"] = str(home / ".config")
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_SYSTEM"] = os.devnull
    env["GIT_AUTHOR_NAME"] = env["GIT_COMMITTER_NAME"] = "gft test"
    env["GIT_AUTHOR_EMAIL"] = env["GIT_COMMITTER_EMAIL"] = "test@example.invalid"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GFT_LFS_STATE"] = str(tmp_path / "state")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(name, None)
    return env


def _run(
    args: list[str],
    cwd: Path,
    env: dict[str, str],
    *,
    check: bool = True,
    extra: Optional[dict[str, str]] = None,
) -> subprocess.CompletedProcess[str]:
    process = subprocess.run(
        args,
        cwd=str(cwd),
        env={**env, **(extra or {})},
        capture_output=True,
        text=True,
        timeout=300,
    )
    if check and process.returncode != 0:
        raise AssertionError(
            f"{args} failed ({process.returncode}):\n{process.stdout}\n{process.stderr}"
        )
    return process


def _init_repo(repo: Path, env: dict[str, str]) -> None:
    repo.mkdir()
    _run(["git", "init", "-q", "-b", "main", "."], repo, env)
    _run(["git", "lfs", "install", "--local"], repo, env)
    _run(["git", "lfs", "track", "*.bin"], repo, env)


def _configure_agent(repo: Path, env: dict[str, str], agent: Path) -> None:
    for key, value in (
        ("lfs.customtransfer.gofile.path", str(agent)),
        ("lfs.customtransfer.gofile.args", f"{FOLDER_ID} --lfs-mode transfer"),
        ("lfs.customtransfer.gofile.concurrent", "false"),
        ("lfs.standalonetransferagent", "gofile"),
        ("remote.origin.url", "https://example.invalid/repo.git"),
        ("remote.origin.lfsurl", f"https://gofile.io/d/{FOLDER_ID}"),
    ):
        _run(["git", "config", key, value], repo, env)


def _prepare(tmp_path: Path) -> tuple[dict[str, str], Path, dict[str, bytes]]:
    git_lfs = _git_lfs_binary()
    assert git_lfs is not None
    env = _environment(tmp_path, git_lfs)
    agent = tmp_path / "agent.py"
    agent.write_text(AGENT.format(python=sys.executable, root=str(REPO_ROOT)), encoding="utf-8")
    agent.chmod(0o755)

    source = tmp_path / "source"
    _init_repo(source, env)
    payloads = {
        "a.bin": os.urandom(100_000),
        "b.bin": b"repeatable payload\n" * 20_000,
        "notes.txt": b"not an LFS object\n",
    }
    for name, data in payloads.items():
        (source / name).write_bytes(data)
    _run(["git", "add", "-A"], source, env)
    _run(["git", "commit", "-qm", "payload"], source, env)
    _configure_agent(source, env, agent)
    _run(["git", "lfs", "push", "origin", "main"], source, env)
    return env, agent, payloads


def _clone(tmp_path: Path, env: dict[str, str], agent: Path) -> Path:
    clone = tmp_path / "clone"
    _run(
        ["git", "clone", "-q", str(tmp_path / "source"), str(clone)],
        tmp_path,
        env,
        extra={"GIT_LFS_SKIP_SMUDGE": "1"},
    )
    # A clone has no LFS filters until they are installed for that repository.
    _run(["git", "lfs", "install", "--local"], clone, env)
    _configure_agent(clone, env, agent)
    return clone


def _state(tmp_path: Path) -> dict[str, Any]:
    return json.loads((tmp_path / "state" / "state.json").read_text(encoding="utf-8"))


def test_real_git_lfs_push_and_pull_through_the_agent(tmp_path: Path) -> None:
    env, agent, payloads = _prepare(tmp_path)

    # Every LFS object landed under <folder>/<oid[:2]>/<oid> with the exact bytes;
    # the plain file was never sent through the agent.
    state = _state(tmp_path)
    stored = {entry["name"]: entry for entry in state["files"].values()}
    for name in ("a.bin", "b.bin"):
        oid = hashlib.sha256(payloads[name]).hexdigest()
        assert oid in stored
        entry = stored[oid]
        assert entry["size"] == len(payloads[name])
        blob = (tmp_path / "state" / "blobs" / entry["id"]).read_bytes()
        assert hashlib.sha256(blob).hexdigest() == oid
        shard = next(
            child
            for child in state["folders"][FOLDER_ID]["children"].values()
            if child["name"] == oid[:2]
        )
        assert entry["id"] in state["folders"][shard["id"]]["children"]
    assert "notes.txt" not in stored

    clone = _clone(tmp_path, env, agent)
    # Before the pull the clone only holds LFS pointer files.
    assert (clone / "a.bin").read_bytes().startswith(b"version https://git-lfs.github.com/spec/v1")
    _run(["git", "lfs", "pull", "origin", "main"], clone, env)
    for name, data in payloads.items():
        assert (clone / name).read_bytes() == data


def test_real_git_lfs_reports_agent_errors(tmp_path: Path) -> None:
    env, agent, payloads = _prepare(tmp_path)

    # Remove one stored object: the agent answers `complete` with an error.
    state_path = tmp_path / "state" / "state.json"
    state = _state(tmp_path)
    victim = next(iter(state["files"]))
    victim_oid = str(state["files"][victim]["name"])
    del state["files"][victim]
    for folder in state["folders"].values():
        folder["children"].pop(victim, None)
    state_path.write_text(json.dumps(state), encoding="utf-8")
    victim_name = next(
        name for name, data in payloads.items() if hashlib.sha256(data).hexdigest() == victim_oid
    )
    survivor = "b.bin" if victim_name == "a.bin" else "a.bin"

    clone = _clone(tmp_path, env, agent)
    result = _run(["git", "lfs", "pull", "origin", "main"], clone, env, check=False)
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "LFS object not found on Gofile" in output
    # The surviving object was still restored; the missing one stayed a pointer.
    assert (clone / survivor).read_bytes() == payloads[survivor]
    pointer = (clone / victim_name).read_bytes()
    assert pointer.startswith(b"version https://git-lfs.github.com/spec/v1")
