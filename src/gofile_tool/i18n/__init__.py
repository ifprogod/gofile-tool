"""User-facing message localization: English default, Vietnamese catalog.

Language is process-global and set once by the CLI (`--lang` or `GFT_LANG`); the Python SDK keeps
English unless the caller opts in. Error codes are never translated, and unknown strings fall back
to English.
"""

import os
import re
from collections.abc import Sequence
from typing import Callable, Optional, overload

from .catalog import CATALOG, NETWORK_AUTH_REQUIRED, STDIN_AUTH_CONFLICT
from .segments import _SEGMENTS

__all__ = [
    "CATALOG",
    "LANG",
    "LANGUAGES",
    "NETWORK_AUTH_REQUIRED",
    "STDIN_AUTH_CONFLICT",
    "configure_from_argv",
    "set_language",
    "translate",
]

LANG = "en"
LANGUAGES = ("en", "vi")

# Composite messages that embed dynamic segments are rewritten by rule; constant
# messages use the exact-match catalog.
_RULES: tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], str]], ...] = (
    (re.compile(r"^(.+) requires (.+)$"), lambda m: f"{m.group(1)} yêu cầu {m.group(2)}"),
    (
        re.compile(r"^(\d+) of (\d+) files failed$"),
        lambda m: f"{m.group(1)}/{m.group(2)} file thất bại",
    ),
)


def set_language(lang: str) -> None:
    """Set the process-global message language; validated against LANGUAGES."""
    global LANG
    if lang not in LANGUAGES:
        from gofile_tool.errors import GofileError

        raise GofileError("INVALID_INPUT", "Language must be 'en' or 'vi'")
    LANG = lang


def configure_from_argv(argv: Optional[Sequence[str]]) -> None:
    """Apply --lang or GFT_LANG before argument parsing so early CLI errors localize."""
    chosen: Optional[str] = None
    if argv is not None:
        items = list(argv)
        for index, argument in enumerate(items):
            if argument == "--lang" and index + 1 < len(items):
                chosen = items[index + 1]
            elif argument.startswith("--lang="):
                chosen = argument.split("=", 1)[1]
    set_language(chosen or os.environ.get("GFT_LANG") or "en")


@overload
def translate(text: str) -> str:
    """Translate one string; codes, identifiers and unknown text pass through."""
    ...


@overload
def translate(text: object) -> object:
    """Return a non-string value unchanged."""
    ...


def translate(text: object) -> object:
    """Translate presentation text; codes, identifiers and unknown text pass through."""
    if LANG == "en" or not isinstance(text, str) or not text:
        return text
    hit = CATALOG.get(text)
    if hit is not None:
        return hit
    for pattern, build in _RULES:
        match = pattern.match(text)
        if match:
            # Compose with the segment pass so dynamic tails (flags, paths)
            # that only segments know about still translate after the rule.
            text = build(match)
            break
    for english, localized in _SEGMENTS:
        if english in text:
            text = text.replace(english, localized)
    return text
