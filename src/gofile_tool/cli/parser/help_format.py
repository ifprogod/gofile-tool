"""The help formatter shared by every `gft` parser.

`argparse` writes one option after another with no separator, and it decides the width of the
description column from the longest invocation it has to print. On a narrow terminal - a phone,
a split pane, `gft help | less` in a 40-column window - the invocation pushes the description into
a two-word column and the wrapped remainder of one option sits directly above the next option's
flag. A reader then parses "once at the back of the line --region-probe" as one sentence.

`GftHelpFormatter` fixes both halves of that: entries are separated by a blank line, and the
description column never takes more than about a third of the terminal, so at small widths the
invocation moves onto its own line and the text keeps a usable column. Hand-laid blocks (the
command groups, the quick start, the credential note) keep their authored columns, but a single
line that is wider than the terminal is wrapped at its own content column instead of running off
the screen. One exception is deliberate: an `Example:` line is never wrapped, because a command
line broken across two rows cannot be pasted back into a shell.

The formatter is installed by every parser in the CLI - the main parser, the front-end parsers
(`check`, `queue`, `profile`, `skill`, `plugin`, `state`) and the `gft-mcp` launcher - so every
help page a user can reach is spaced and wrapped the same way.
"""

from __future__ import annotations

import argparse
import re
import shutil
import textwrap

# Below this many columns the description column would be under about 24 cells, which wraps most
# help strings into four or more lines. The invocation then goes on its own line instead.
_NARROW_COLUMNS = 72

# A wrapped line never goes narrower than this: some option names are longer than a small terminal
# is wide, and squeezing the text into the leftover cells produces one word per line.
_MIN_TEXT_COLUMNS = 8


def terminal_width() -> int:
    """Return the terminal width the help pages are laid out for."""
    return shutil.get_terminal_size(fallback=(100, 24)).columns


def _columns(body: str, width: int) -> tuple[str, str]:
    """Return the line with its label gap normalised, plus the indent its continuations use.

    The overview blocks are laid out by hand as ``  Transfer    download (dl, d) · upload ...`` or
    ``  gft help COMMAND    focused help ...``: a label, a run of spaces, then the text. A wrapped
    continuation belongs under that text column, not under the label. Prose has no such gap and
    gets no extra indent. When the authored text column sits past the middle of the terminal, the
    gap is collapsed to two spaces first, so a phone keeps room for actual words.
    """
    stripped = body.lstrip()
    lead = body[: len(body) - len(stripped)]
    match = re.search(r"\s{2,}", stripped)
    if match is None or match.start() == 0:
        return body, ""
    label, gap = stripped[: match.start()], len(match.group())
    text = stripped[match.end() :]
    if len(lead) + len(label) + gap > width // 2:
        gap = 2
        body = lead + label + " " * gap + text
    return body, " " * (len(label) + gap)


def wrap_block(text: str, width: int | None = None, indent: str = "") -> str:
    """Wrap the over-long lines of a hand-laid text block, leaving the short ones untouched.

    Line structure is information here: a block authored with columns must not be reflowed into a
    paragraph, so each line is treated on its own. An `Example:` line is copied verbatim because it
    is a command to paste, not prose to read.
    """
    if width is None:
        width = terminal_width()
    if all(len(line) <= width for line in text.splitlines()):
        return text
    rendered: list[str] = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\n")
        newline = "\n" if line.endswith("\n") else ""
        if len(body) <= width or body.lstrip().startswith("Example:"):
            rendered.append(indent + body + newline)
            continue
        body, hanging = _columns(body, width)
        lead = " " * (len(body) - len(body.lstrip()))
        pieces = textwrap.wrap(
            body,
            width=max(width, len(lead) + _MIN_TEXT_COLUMNS),
            subsequent_indent=lead + hanging,
            break_long_words=False,
            break_on_hyphens=False,
        )
        rendered.extend(indent + piece + "\n" for piece in pieces)
        # Only the last piece keeps the original terminator; the rest already end with a newline.
        rendered[-1] = rendered[-1][: -len("\n")] + newline
    return "".join(rendered)


class GftHelpFormatter(argparse.RawDescriptionHelpFormatter):
    """Space entries apart and keep every column readable at any terminal width."""

    def __init__(
        self,
        prog: str,
        indent_increment: int = 2,
        max_help_position: int = 24,
        width: int | None = None,
    ) -> None:
        if width is None:
            width = terminal_width()
        if width < _NARROW_COLUMNS:
            # Force argparse to stack the invocation above its description instead of squeezing
            # the text into whatever is left of the line.
            max_help_position = min(max_help_position, _MIN_TEXT_COLUMNS)
        else:
            max_help_position = min(max(max_help_position, 24), width // 2)
        super().__init__(
            prog,
            indent_increment=indent_increment,
            max_help_position=max_help_position,
            width=width,
        )

    def _fill_text(self, text: str, width: int, indent: str) -> str:
        """Preserve the authored layout of a block, wrapping only what would overflow."""
        if all(len(line) <= width for line in text.splitlines()):
            return super()._fill_text(text, width, indent)
        return wrap_block(text, width, indent)

    def _format_action(self, action: argparse.Action) -> str:
        """Terminate every option entry with a blank line, so entries never run together."""
        # `argparse` already terminates the entry with one newline; the second one is the
        # separator that keeps a wrapped description from reading as the next flag.
        return super()._format_action(action).rstrip("\n") + "\n\n"
