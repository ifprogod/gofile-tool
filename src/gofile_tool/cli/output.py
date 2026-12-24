"""Render caller-supplied envelopes; do not assume arbitrary data is sanitized."""

import json
import os
import sys
from argparse import Namespace
from collections.abc import Sequence
from typing import Any, Optional, Protocol, TextIO, cast


def empty_envelope() -> dict[str, Any]:
    """Return a fresh failure envelope with the schema version and no result."""
    return {
        "schema_version": "1",
        "ok": False,
        "command": None,
        "data": None,
        "error": None,
        "warnings": [],
    }


def output_mode(args: Optional[Namespace] = None, argv: Optional[Sequence[str]] = None) -> str:
    """Return `json`, `plain`, or `rich` from arguments, raw argv, or terminal capability."""
    if args and args.json:
        return "json"
    if args and getattr(args, "stream_json", False):
        # JSON Lines events precede the envelope; the summary line must stay JSON.
        return "json"
    if args and args.format != "auto":
        return cast(str, args.format)
    if args is None and argv is not None:
        items = list(argv)
        if "--json" in items or "--stream-json" in items:
            return "json"
        for index, argument in enumerate(items):
            if argument == "--format" and index + 1 < len(items):
                candidate = items[index + 1]
                if candidate in ("json", "plain", "rich"):
                    return candidate
            elif argument.startswith("--format="):
                candidate = argument.split("=", 1)[1]
                if candidate in ("json", "plain", "rich"):
                    return candidate
    return "rich" if sys.stdout.isatty() else "json"


class HelpStream(Protocol):
    """Minimal stream surface used to write help text."""

    def write(self, text: str, /) -> object:
        """Write `text` to the stream."""
        ...


def write_help(text: str, stream: HelpStream, *, no_color: bool = False) -> None:
    """Style terminal help lazily; redirected and no-color help stays plain text."""
    if not getattr(stream, "isatty", lambda: False)() or no_color or os.environ.get("NO_COLOR"):
        stream.write(text)
        return
    from rich.console import Console
    from rich.text import Text

    styled = Text()
    for line in text.splitlines(keepends=True):
        if line.startswith("usage:"):
            style = "bold cyan"
        elif (
            line.strip()
            and not line[0].isspace()
            and (line.rstrip().endswith(":") or line.strip().isupper())
        ):
            style = "bold cyan"
        else:
            style = "default"
        styled.append(line, style=style)
    Console(file=cast(TextIO, stream), highlight=False).print(styled, end="", soft_wrap=True)


# Keep terminal work bounded; machine output always contains the complete result.
MAX_DISPLAY_FILES = 50


def format_size(value: object) -> str:
    """Format integer byte counts without floating-point overflow or invented data."""
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return "—"
    divisor = 1
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < divisor * 1024:
            if divisor == 1:
                return f"{value} B"
            tenths = (value * 10 + divisor // 2) // divisor
            return f"{tenths // 10}.{tenths % 10} {unit}"
        divisor *= 1024
    tenths = (value * 10 + divisor // 2) // divisor
    return f"{tenths // 10}.{tenths % 10} PiB"


def compression_mention(data: object) -> Optional[str]:
    """One-line terminal mention of a pack-inspect compression summary, if present."""
    if not isinstance(data, dict) or not isinstance(data.get("compression"), dict):
        return None
    summary = data["compression"]
    parts = data.get("parts")
    total = len(parts) if isinstance(parts, list) else 0
    counts = summary.get("codec_counts")
    codec_text = ""
    if isinstance(counts, dict) and counts:
        codec_text = " (" + ", ".join(f"{k}: {v}" for k, v in counts.items()) + ")"
    compressed = summary.get("parts_compressed", 0)
    line = f"compression: {compressed}/{total} parts{codec_text}"
    if isinstance(summary.get("wire_bytes"), int):
        line += (
            f" · wire {format_size(summary['wire_bytes'])}"
            f" of {format_size(summary.get('total_size'))}"
        )
    else:
        line += " · wire size not recorded"
    return line


def resumed_mention(data: object) -> Optional[str]:
    """One-line terminal mention when a pack-upload skipped journaled parts."""
    if not isinstance(data, dict):
        return None
    resumed = data.get("resumed_parts")
    total = data.get("part_count")
    if not isinstance(resumed, int) or isinstance(resumed, bool) or resumed <= 0:
        return None
    if not isinstance(total, int) or isinstance(total, bool):
        return None
    return f"resumed: {resumed}/{total} parts skipped"


def emit(
    envelope: dict[str, Any],
    mode: str = "json",
    no_color: bool = False,
    *,
    theme: str = "cyan",
    width: Optional[int] = None,
    rows: int = MAX_DISPLAY_FILES,
    compact: bool = False,
) -> None:
    """Render one envelope as JSON, plain text, or Rich output, translating warnings."""
    from gofile_tool.cli.transfer_progress import stop
    from gofile_tool.i18n import translate

    stop()  # clear the live progress bar before the final envelope renders
    if envelope.get("warnings"):
        envelope = dict(envelope, warnings=[translate(w) for w in envelope["warnings"]])
    if mode == "json":
        print(json.dumps(envelope, ensure_ascii=True))
        return
    if mode == "plain":
        _emit_plain(envelope)
        return
    from rich.console import Console
    from rich.panel import Panel
    from rich.text import Text

    from gofile_tool.cli.presentation import THEMES

    accent = THEMES[theme]
    console = Console(
        no_color=no_color or theme == "mono" or bool(os.environ.get("NO_COLOR")), width=width
    )
    preview = isinstance(envelope.get("data"), dict) and envelope["data"].get("preview") is True
    label = ("PREVIEW" if preview else "SUCCESS") if envelope["ok"] else "FAILED"
    color = "green" if envelope["ok"] else "red"
    if compact:
        console.print(
            Text(f"GFT · {label} · {envelope['command'] or 'gft'}", style="bold " + color)
        )
    else:
        console.print(
            Panel(
                Text(f"{label}  ·  {envelope['command'] or 'gft'}", style="bold " + color),
                title="GFT",
                border_style=color,
                padding=(0, 1),
            )
        )
    if envelope["error"]:
        console.print(
            Text(envelope["error"]["code"] + ": " + envelope["error"]["message"], style="red")
        )
        suggestion = envelope["error"].get("suggestion")
        if suggestion:
            console.print(Text("hint: " + str(suggestion), style="dim"))
    _rich_data_panel(console, envelope["data"], accent, rows)
    for warning in envelope.get("warnings", []):
        console.print(Text(warning, style="yellow"))


def _emit_plain(envelope: dict[str, Any]) -> None:
    """Render one envelope as plain text."""
    print(("OK" if envelope["ok"] else "ERROR") + " · " + str(envelope["command"] or "gft"))
    mention = compression_mention(envelope["data"])
    if mention:
        print(mention)
    resume_line = resumed_mention(envelope["data"])
    if resume_line:
        print(resume_line)
    if envelope["error"]:
        print(envelope["error"]["code"] + ": " + envelope["error"]["message"])
        if envelope["error"].get("suggestion"):
            print("hint: " + str(envelope["error"]["suggestion"]))
    if envelope["data"] is not None:
        print(json.dumps(envelope["data"], ensure_ascii=False, indent=2))
    for warning in envelope.get("warnings", []):
        print("WARNING: " + str(warning))


def _rich_data_panel(console: Any, data: Any, accent: str, rows: int) -> None:
    """Render the data section of an envelope in Rich mode."""
    from rich import box
    from rich.table import Table
    from rich.text import Text

    from gofile_tool.cli.presentation import render_records

    mention = compression_mention(data)
    if mention:
        console.print(Text(mention, style="dim"))
    resume_line = resumed_mention(data)
    if resume_line:
        console.print(Text(resume_line, style="dim"))
    if isinstance(data, dict) and "files" in data:
        files = data["files"]
        table = Table(
            box=box.SIMPLE_HEAVY,
            header_style="bold " + accent,
            expand=True,
            pad_edge=False,
            show_edge=False,
        )
        table.add_column("FILE", ratio=3, overflow="ellipsis")
        table.add_column("RESULT", no_wrap=True)
        table.add_column("SIZE", justify="right", no_wrap=True)
        table.add_column("INTEGRITY", ratio=2)
        for f in files[:rows]:
            if f.get("planned"):
                status = "planned"
            elif "ok" not in f:
                status = "listed"
            else:
                status = "done" if f["ok"] else "failed"
            table.add_row(
                Text(str(f.get("file", f.get("name", "")))),
                Text(status, style="red" if status == "failed" else accent),
                format_size(f.get("size")),
                "MD5 OK"
                if f.get("md5_ok")
                else ("verified / skipped" if f.get("skipped") else "—"),
            )
            if f.get("error"):
                console.print(Text(str(f["error"]["message"]), style="red"))
            for warning in f.get("warnings", []):
                console.print(Text(warning, style="yellow"))
        console.print(table)
        console.print(Text(f"{len(files)} file(s) · showing {min(len(files), rows)}", style="dim"))
        if len(files) > rows:
            console.print(Text("Use --json for all results, errors and warnings.", style="dim"))
    elif isinstance(data, dict) and isinstance(data.get("rendered"), str):
        console.print(Text.from_ansi(data["rendered"]))
    elif isinstance(data, dict) and render_records(console, data, accent, rows):
        pass
    elif data is not None:
        console.print_json(json.dumps(data, ensure_ascii=False))
