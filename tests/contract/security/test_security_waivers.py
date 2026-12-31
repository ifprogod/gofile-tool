"""Keep Bandit waivers narrowly scoped and visible to reviewers."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "src" / "gofile_tool"


def test_bandit_waivers_are_exactly_the_reviewed_set():
    expected = {
        (
            "authentication/provider.py",
            "import subprocess  # nosec B404  # isolated browser worker requires process supervision",
        ),
        (
            "authentication/provider.py",
            "shell=False,  # nosec B603  # fixed interpreter/module; secrets go through stdin",
        ),
        (
            "cli/supervisor/entry.py",
            "import subprocess  # nosec B404  # deadline and process-tree supervision require subprocess",
        ),
        (
            "cli/supervisor/entry.py",
            "shell=False,  # nosec B603  # trusted worker command; external data uses stdin",
        ),
        (
            "cli/supervisor/process.py",
            "import subprocess  # nosec B404  # deadline and process-tree supervision require subprocess",
        ),
        (
            "cli/supervisor/process.py",
            "shell=False,  # nosec B603  # system-directory taskkill and child PID only",
        ),
        (
            "suggestions.py",
            '"PASSWORD_REQUIRED": "Pass the folder password via --password-env VAR.",  # nosec B105  # help text, not a credential',
        ),
        (
            "suggestions.py",
            """"Install a token provider: pip install 'gofile-tool[quickjs]' and pass "  # nosec B105  # hint text, not a credential""",
        ),
        (
            "plugins/store.py",
            "exec(code, module.__dict__)  # nosec S102  # allowlisted, hash-pinned plugin body",
        ),
        (
            "transfers/plan_token.py",
            'TOKEN_PREFIX = "gftplan1"  # nosec B105  # public format marker, not a credential',
        ),
        (
            "transfers/verify_sample.py",
            "return sorted(random.Random(seed).sample(range(count), chosen))  # nosec B311",
        ),
        (
            "cli/command_handlers/serve.py",
            "import subprocess  # nosec B404  # rclone is the mount implementation",
        ),
        (
            "cli/command_handlers/serve.py",
            "completed = subprocess.run(argv, check=False)  # nosec B603  # fixed rclone argv, no shell",
        ),
        (
            "jobs/daemon/runner.py",
            "import subprocess  # nosec B404  # the daemon runs operator-configured child commands",
        ),
        (
            "jobs/daemon/runner.py",
            "exit_code = subprocess.run(  # nosec B603  # argv comes from the operator's own config file",
        ),
        (
            "jobs/history.py",
            'statement = f"SELECT {_COLUMNS} FROM files WHERE {predicate} ORDER BY path LIMIT ?"'
            "  # nosec B608",
        ),
        (
            "i18n/catalog.py",
            '"Use only one of --token-stdin, --token-file, --token-pool, --token-keyring, or'
            ' GOFILE_TOKEN": "Chỉ dùng một trong --token-stdin, --token-file, --token-pool,'
            ' --token-keyring hoặc GOFILE_TOKEN",  # nosec B105  # translated help text, not a'
            " credential",
        ),
    }
    actual = []
    for path in ROOT.rglob("*.py"):
        actual.extend(
            (path.relative_to(ROOT).as_posix(), line.strip())
            for line in path.read_text(encoding="utf-8").splitlines()
            if "# nosec" in line or "#nosec" in line
        )
    assert len(actual) == len(expected)
    assert set(actual) == expected


def test_ci_runs_bandit_with_and_without_waivers():
    workflow = (ROOT.parents[1] / ".github" / "workflows" / "tests.yml").read_text()
    from tools.dev import commands

    assert "python tools/dev.py security" in workflow
    assert commands("security") == (("-m", "bandit", "-r", "src/gofile_tool", "-q"),)
    assert "bandit -r src/gofile_tool --ignore-nosec -q -f json" in workflow
    assert "bandit-unfiltered.json" in workflow
