"""Generate offline, allowlisted diagnostics; never serialize argv, environment values, or logs."""

import importlib.util
import json
import os
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from gofile_tool import __version__
from gofile_tool.filesystem.store import ANCHORED, SafeStore

# Windows is issue #94's epic: the write path still leans on POSIX descriptors, so `gft` reports
# the gap here instead of failing later inside a transfer.
SUPPORTED_PLATFORMS = ("linux", "darwin")


def _quickjs_selftest() -> bool:
    """Report whether the embedded QuickJS engine imports and evaluates (offline)."""
    try:
        if importlib.util.find_spec("quickjs") is None:
            return False
        engine: Any = importlib.import_module("quickjs")
        result: Any = engine.Context().eval("1 + 1")
        return bool(result == 2)
    except Exception:  # noqa: BLE001  # a broken engine must degrade to a warning, not crash
        return False


def _platform_check() -> dict[str, str]:
    """Report whether this interpreter's platform is one the runtime supports today."""
    if sys.platform in SUPPORTED_PLATFORMS:
        return {
            "code": "PLATFORM_SUPPORT",
            "status": "ok",
            "remediation": (
                "Stay on Linux or macOS; keep the POSIX filesystem guard enabled and do not "
                "disable it to work around a permission error."
            ),
        }
    return {
        "code": "PLATFORM_SUPPORT",
        "status": "warning",
        "remediation": (
            f"{sys.platform} is not supported yet: the write path still relies on POSIX "
            "descriptors (issue #94). Run gofile-tool inside WSL2 or a Linux container; "
            "planning and --dry-run commands work, transfers may fail with FILESYSTEM_ERROR."
        ),
    }


# Concrete next steps per advisory check code; a check that is already `ok` never appears in a plan.
FIX_COMMANDS: dict[str, tuple[str, ...]] = {
    "PLATFORM_SUPPORT": (
        "docker run --rm --network none --read-only --tmpfs /tmp "
        "ghcr.io/ifprogod/gofile-tool:latest doctor --local",
        "wsl --install -d Ubuntu",
    ),
    "OUTPUT_DIRECTORY": ("gft doctor --local -o <an existing directory you own>",),
    "PROXY_CONFIGURATION": (
        "gft env --json",
        "gft doctor --local",
    ),
    "BROWSER_SANDBOX": ("gft doctor --local",),
    "TOKEN_PROVIDER": (
        "python -m pip install --upgrade 'gofile-tool[quickjs]'",
        "gft env --json",
    ),
    "RCLONE": (
        "brew install rclone",
        "curl https://rclone.org/install.sh | sudo bash",
        "gft serve CONTENT_ID --protocol webdav",
    ),
}


def fix_plan(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Return one entry per check that is not `ok`, with the commands that would resolve it."""
    plan: list[dict[str, Any]] = []
    for check in report.get("checks", []):
        if check.get("status") == "ok":
            continue
        code = str(check.get("code", ""))
        plan.append(
            {
                "code": code,
                "status": check.get("status"),
                "commands": list(FIX_COMMANDS.get(code, ())),
                "note": check.get("remediation", ""),
            }
        )
    return plan


def local_report(
    output: str = ".", *, proxy: Optional[str] = None, sandbox: bool = True
) -> dict[str, Any]:
    """Run read-only advisory checks; do not claim network, ACL, or native-platform certification."""
    checks: list[dict[str, str]] = [_platform_check()]
    path = Path(output)
    ready = path.is_dir() and os.access(path, os.W_OK)
    checks.append(
        {
            "code": "OUTPUT_DIRECTORY",
            "status": "ok" if ready else "warning",
            "remediation": "Use an existing writable output directory; no write probe was performed.",
        }
    )
    valid_proxy = True
    if proxy:
        try:
            parsed = urlsplit(proxy)
            valid_proxy = (
                parsed.scheme in ("http", "https", "socks5", "socks5h")
                and bool(parsed.hostname)
                and (parsed.port is None or 1 <= parsed.port <= 65535)
                and not parsed.query
                and not parsed.fragment
            )
        except ValueError:
            valid_proxy = False
    checks.append(
        {
            "code": "PROXY_CONFIGURATION",
            "status": "ok" if valid_proxy else "warning",
            "remediation": "Use an HTTP(S) or SOCKS5(h) proxy URL with a valid host/port; no connection was attempted.",
        }
    )
    checks.append(
        {
            "code": "BROWSER_SANDBOX",
            "status": "ok" if sandbox else "warning",
            "remediation": "Keep the browser sandbox enabled; local checks do not launch Chromium.",
        }
    )
    checks.append(
        {
            "code": "TOKEN_PROVIDER",
            "status": "ok" if _quickjs_selftest() else "warning",
            "remediation": (
                "Install the embedded engine with pip install 'gofile-tool[quickjs]' "
                "(or pass --auth-mode browser) before the first transfer needs a website token."
            ),
        }
    )
    # `serve --mount` shells out to rclone; report its absence here, where the
    # operator is already looking, instead of at mount time. `which` only: never
    # run rclone, so the report stays offline. The resolved path is deliberately
    # not part of the payload — a path under a home directory would make the
    # report unsafe to paste into an issue, and `command -v rclone` answers it.
    try:
        found = shutil.which("rclone") is not None
    except Exception:  # noqa: BLE001  # a failed lookup must degrade to a warning, not crash
        found = False
    checks.append(
        {
            "code": "RCLONE",
            "status": "ok" if found else "warning",
            "remediation": (
                "rclone is on PATH; `gft serve --mount DIR` can mount the WebDAV gateway."
                if found
                else "Install rclone (https://rclone.org/install/) for `gft serve --mount`, "
                "or use `gft serve --protocol webdav` with any WebDAV client."
            ),
        }
    )
    return {
        "diagnostic_version": 1,
        "diagnostic_id": uuid.uuid4().hex,
        "version": __version__,
        "python": ".".join(map(str, sys.version_info[:3])),
        "platform": sys.platform,
        "filesystem_guard": "posix-dirfd-nofollow" if ANCHORED else "portable-private-directory",
        "extras": {
            name: importlib.util.find_spec(name) is not None
            for name in ("playwright", "quickjs", "cryptography", "mcp")
        },
        "proxy_configured": bool(proxy),
        "checks": checks,
        "advisory": True,
        "network_access": False,
        "credential_access": False,
        "telemetry": False,
    }


def export_report(
    filename: str, *, output: str = ".", proxy: Optional[str] = None, sandbox: bool = True
) -> dict[str, Any]:
    """Create a 0600 export of locally generated facts; never export arbitrary caller data."""
    path = Path(filename)
    if not path.is_absolute():
        # A relative name belongs in the requested output directory, and the
        # advisory check must describe the directory the file is written to.
        path = Path(output) / path
    path = path.absolute()
    report = local_report(str(path.parent), proxy=proxy, sandbox=sandbox)
    with SafeStore(path.parent, {"name": path.name}) as store:
        with store.open("", "xb") as stream:
            stream.write((json.dumps(report, ensure_ascii=True, sort_keys=True) + "\n").encode())
            stream.flush()
            os.fsync(stream.fileno())
    return report
