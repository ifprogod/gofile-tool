"""Dual-pane Rich terminal explorer and telemetry dashboard (`gft tui`).

Renders local workspace and remote Gofile content/quota side by side. A deterministic single frame
is rendered with `once=True` or `--json`; TTY sessions get an interactive loop (`cd`, `ls`, `up`,
`quota`, `quit`).
"""

import os
import stat
from pathlib import Path
from typing import Any, Callable, Optional, Union

from rich.columns import Columns
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from gofile_tool import telemetry
from gofile_tool.api.quota import compute_quota
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import NameGuard, normalize_code


def _human_bytes(num: int) -> str:
    val = float(max(0, num))
    for unit in ("B", "KiB", "MiB", "GiB"):
        if val < 1024.0:
            return f"{int(val)} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} TiB"


def _coerce_size(value: Any) -> int:
    """Remote metadata is untrusted: only a real non-negative integer is a size."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def collect_tui_snapshot(
    client: Any,
    *,
    local_dir: Union[str, os.PathLike[str]] = ".",
    remote_target: Optional[str] = None,
    password: Optional[str] = None,
    max_items: int = 25,
) -> dict[str, Any]:
    """Gather local directory entries, optional remote folder metadata, and quota summary."""
    if type(max_items) is not int or max_items < 1:
        raise GofileError("INVALID_INPUT", "max_items must be a positive integer")
    lroot = Path(local_dir).resolve()
    local_entries = _local_entries(lroot, max_items)
    resolved_target, quota_info = _quota_and_target(client, remote_target)
    remote_entries, remote_name = _remote_entries(client, resolved_target, max_items, password)
    return {
        "ok": True,
        "local_root": str(lroot),
        "local_entries": local_entries,
        "remote_target": resolved_target,
        "remote_name": remote_name,
        "remote_entries": remote_entries,
        "quota": quota_info,
        "activity": telemetry.read_activity(),
        "active": telemetry.read_active(),
    }


def _local_entries(lroot: Path, max_items: int) -> list[dict[str, Any]]:
    """List up to `max_items` local entries (folders first, vanished entries skipped)."""
    local_entries: list[dict[str, Any]] = []
    if lroot.is_dir():
        for entry in sorted(
            lroot.iterdir(),
            # Folders first; a symlink is never grouped with the folders it points at.
            key=lambda p: (not p.is_dir() or p.is_symlink(), p.name.lower()),
        )[:max_items]:
            try:
                # `lstat` describes the directory entry itself: a symlink is listed
                # as a link, never as the file or folder it points at.
                info = entry.lstat()
            except OSError:
                continue  # the entry vanished between listing and stat
            is_dir = stat.S_ISDIR(info.st_mode)
            local_entries.append(
                {
                    "name": entry.name + ("/" if is_dir else ""),
                    "type": "dir" if is_dir else "file",
                    "size": info.st_size if stat.S_ISREG(info.st_mode) else 0,
                }
            )
    return local_entries


def _quota_and_target(
    client: Any, remote_target: Optional[str]
) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    """Fetch quota when authorized; resolve the account root folder as fallback target.

    Returns `(resolved_target, quota_info)` in the order the caller unpacks.
    """
    resolved_target = remote_target
    quota_info: Optional[dict[str, Any]] = None
    if getattr(client, "token", None):
        try:
            quota_info = compute_quota(client)
            if not resolved_target:
                acc = client.manage("account")["data"]
                rf = acc.get("rootFolder")
                if isinstance(rf, str) and rf:
                    resolved_target = normalize_code(rf)
        except Exception:
            quota_info = None
    return resolved_target, quota_info


def _remote_entries(
    client: Any, resolved_target: Optional[str], max_items: int, password: Optional[str]
) -> tuple[list[dict[str, Any]], str]:
    """List up to `max_items` name-guarded remote children; return entries and folder name."""
    remote_entries: list[dict[str, Any]] = []
    guard = NameGuard(client)
    remote_name = ""
    if resolved_target:
        resp = client.info(
            normalize_code(resolved_target), page=1, page_size=max_items, password=password
        )
        raw_data = resp.get("data")
        rdata = raw_data if isinstance(raw_data, dict) else {}
        remote_name = str(rdata.get("name") or resolved_target)
        children = rdata.get("children") or {}
        if not isinstance(children, (dict, list, tuple)):
            children = {}
        vals = children.values() if isinstance(children, dict) else children
        for ch in vals:
            if not isinstance(ch, dict):
                continue
            ctype = str(ch.get("type") or "file")
            if not guard.allows(ch.get("name")):
                continue
            cname = str(ch.get("name"))
            remote_entries.append(
                {
                    "id": str(ch.get("id") or ""),
                    "name": cname + ("/" if ctype == "folder" else ""),
                    "type": ctype,
                    "size": _coerce_size(ch.get("size")),
                }
            )
    return remote_entries, remote_name


def render_tui_snapshot(
    snapshot: dict[str, Any], *, no_color: bool = False, width: int = 110
) -> str:
    """Render `snapshot` into an ANSI/plain dual-pane string via Rich `Console`."""
    buf_console = Console(record=True, no_color=no_color, width=width)

    ltable = Table(expand=True, show_edge=False)
    ltable.add_column("Local Name", overflow="fold")
    ltable.add_column("Size", justify="right")
    for item in snapshot["local_entries"]:
        ltable.add_row(
            str(item["name"]),
            "<DIR>" if item["type"] == "dir" else _human_bytes(int(item["size"])),
        )
    left_panel = Panel(ltable, title=f"Local · {snapshot['local_root']}")

    rtable = Table(expand=True, show_edge=False)
    rtable.add_column("Remote Name", overflow="fold")
    rtable.add_column("Size", justify="right")
    for item in snapshot["remote_entries"]:
        rtable.add_row(
            str(item["name"]),
            "<DIR>" if item["type"] == "folder" else _human_bytes(int(item["size"])),
        )
    rtitle = f"Gofile · {snapshot['remote_name'] or '(no target)'}"
    right_panel = Panel(rtable, title=rtitle)

    buf_console.print(Columns([left_panel, right_panel], expand=True, equal=True))
    quota = snapshot.get("quota")
    if isinstance(quota, dict):
        used = _human_bytes(_coerce_size(quota.get("storage_bytes")))
        traffic = _human_bytes(_coerce_size(quota.get("ip_traffic_30d_bytes")))
        buf_console.print(Panel(f"Storage: {used} · 30d IP Traffic: {traffic}", title="Quota"))
    throughput = _throughput_line(snapshot)
    if throughput:
        buf_console.print(Panel(throughput, title="Throughput"))
    return buf_console.export_text(styles=not no_color)


def _format_eta(seconds: float) -> str:
    """Format an ETA as `47s`, `3m20s`, or `1h05m`."""
    total = max(0, int(seconds))
    if total < 60:
        return f"{total}s"
    if total < 3600:
        return f"{total // 60}m{total % 60:02d}s"
    return f"{total // 3600}h{(total % 3600) // 60:02d}m"


def _throughput_line(snapshot: dict[str, Any]) -> str:
    """Build the one-line throughput canvas: sparkline, rate, ETA, segment retries.

    Returns an empty string when the window has nothing to show, so frames without
    transfer activity stay byte-identical to earlier releases.
    """
    activity = snapshot.get("activity")
    if not isinstance(activity, dict):
        return ""
    points = [p for p in activity.get("points", []) if isinstance(p, int)]
    ewma = activity.get("ewma_bps")
    ewma_f = float(ewma) if isinstance(ewma, (int, float)) and not isinstance(ewma, bool) else 0.0
    retries = activity.get("retries")
    retries_i = int(retries) if isinstance(retries, int) and not isinstance(retries, bool) else 0
    parts: list[str] = []
    if any(points):
        parts.append(telemetry.sparkline([float(p) for p in points]))
    if ewma_f > 0:
        parts.append(f"{_human_bytes(int(ewma_f))}/s")
    active = snapshot.get("active")
    if isinstance(active, dict) and ewma_f > 0:
        total = active.get("total")
        done = active.get("done")
        if isinstance(total, int) and isinstance(done, int) and total > done > 0:
            parts.append(f"ETA {_format_eta((total - done) / ewma_f)}")
    if retries_i > 0:
        parts.append(f"segment retries {retries_i}")
    return " · ".join(parts)


def run_interactive_tui(
    client: Any,
    *,
    local_dir: Union[str, os.PathLike[str]] = ".",
    remote_target: Optional[str] = None,
    password: Optional[str] = None,
    no_color: bool = False,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Run an interactive navigation prompt (`ls <code/id>`, `cd <name>`, `refresh`, `q`)."""
    cur_target = remote_target
    history: list[str] = []
    steps = 0
    while True:
        snap: Optional[dict[str, Any]] = None
        try:
            snap = collect_tui_snapshot(
                client, local_dir=local_dir, remote_target=cur_target, password=password
            )
            output_fn(render_tui_snapshot(snap, no_color=no_color))
        except (GofileError, OSError) as exc:
            # A bad code, a denied folder or a vanished directory must not kill the
            # session; report it and keep the prompt alive.
            output_fn(f"gft-tui: {exc}")
        steps += 1
        try:
            cmd_line = input_fn("gft-tui [ls <id> | cd <folder> | back | q]> ").strip()
        except EOFError:
            break
        if cmd_line in ("q", "quit", "exit"):
            break
        if cmd_line == "back" and history:
            cur_target = history.pop()
        elif cmd_line.startswith("ls "):
            nxt = cmd_line[3:].strip()
            try:
                code = normalize_code(nxt)
            except GofileError as exc:
                output_fn(f"gft-tui: {exc}")
                continue
            if cur_target:
                history.append(cur_target)
            cur_target = code
        elif cmd_line.startswith("cd ") and snap is not None:
            want = cmd_line[3:].strip().rstrip("/")
            for item in snap["remote_entries"]:
                if item["type"] == "folder" and item["name"].rstrip("/") == want and item["id"]:
                    if cur_target:
                        history.append(cur_target)
                    cur_target = normalize_code(str(item["id"]))
                    break
    return {"ok": True, "steps": steps, "final_target": cur_target}
