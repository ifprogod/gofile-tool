"""Presentation-only CLI controls; never change machine result contents."""

import argparse
from typing import Any, Optional

THEMES = {"cyan": "cyan", "violet": "magenta", "ocean": "blue", "mono": "default"}


def terminal_width(value: str) -> int:
    """Parse a terminal width of 40 to 1000 columns."""
    width = int(value)
    if not 40 <= width <= 1000:
        raise argparse.ArgumentTypeError("Width must be 40..1000 columns")
    return width


def display_rows(value: str) -> int:
    """Parse a table row limit of 1 to 100000 rows."""
    rows = int(value)
    if not 1 <= rows <= 100_000:
        raise argparse.ArgumentTypeError("Rows must be 1..100000")
    return rows


def add_display_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the presentation-only `--theme`, `--width`, `--rows`, and `--compact` options."""
    group = parser.add_argument_group("terminal presentation (JSON is unchanged)")
    group.add_argument(
        "--theme",
        choices=tuple(THEMES),
        default="cyan",
        help="terminal accent: cyan, violet, ocean or mono",
    )
    group.add_argument(
        "--width", type=terminal_width, help="terminal columns, 40..1000; default auto"
    )
    group.add_argument(
        "--rows", type=display_rows, default=50, help="maximum table rows, 1..100000; default 50"
    )
    group.add_argument("--compact", action="store_true", help="compact status header without panel")


def display_options(args: Optional[argparse.Namespace]) -> dict[str, Any]:
    """Return the presentation options to pass to `emit` for parsed arguments."""
    return {
        key: getattr(args, key, default)
        for key, default in (("theme", "cyan"), ("width", None), ("rows", 50), ("compact", False))
    }


def render_records(console: Any, data: dict[str, Any], accent: str, rows: int) -> bool:
    """Recognize local catalogs/check results; strings are always literal Rich Text."""
    from rich import box
    from rich.table import Table
    from rich.text import Text

    key = next(
        (
            name
            for name in ("jobs", "targets", "profiles", "commands")
            if isinstance(data.get(name), list)
        ),
        None,
    )
    if key is None:
        return False
    records = data[key]
    table = Table(box=box.SIMPLE_HEAVY, header_style="bold " + accent, expand=True, show_edge=False)
    columns: tuple[str, ...]
    values: list[tuple[str, ...]]
    if key == "jobs":
        columns = ("#", "TARGET", "STATUS", "FILES", "ERROR")
        values = [
            (
                str(item.get("index", "")),
                str(item.get("target", "")),
                str(item.get("status", "unknown")),
                str(item.get("total_files", "—")),
                str(item.get("error_code") or ", ".join(item.get("error_codes", []))),
            )
            for item in records[:rows]
        ]
    elif key == "commands":
        columns = ("COMMAND", "GROUP", "EXAMPLE")
        values = [
            (str(item["command"]), str(item["group"]), str(item["example"]))
            for item in records[:rows]
        ]
    else:
        columns = ("#", key.upper())
        values = [(str(index), str(item)) for index, item in enumerate(records[:rows], 1)]
    for column in columns:
        table.add_column(column, overflow="ellipsis")
    for value in values:
        table.add_row(*(Text(item) for item in value))
    console.print(table)
    console.print(Text(f"{len(records)} {key} · showing {min(len(records), rows)}", style="dim"))
    if len(records) > rows:
        console.print(Text("Use --json for all results, errors and warnings.", style="dim"))
    if key == "jobs":
        summary = " · ".join(
            f"{name}: {data[name]}"
            for name in ("admitted_payload_bytes", "observed_payload_bytes", "failed")
            if name in data
        )
        console.print(Text(summary, style="dim"))
        console.print(Text("Download checks do not prove retention renewal.", style="dim"))
    return True
