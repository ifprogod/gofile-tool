"""User-facing message localization: English default, Vietnamese catalog.

Language is process-global and set once by the CLI (`--lang` or `GFT_LANG`); the Python SDK keeps
English unless the caller opts in. Error codes are never translated, and unknown strings fall back
to English.
"""

import os
import re
from collections.abc import Sequence
from typing import Callable, Optional, overload

from .catalog import CATALOG, NETWORK_AUTH_REQUIRED, STDIN_AUTH_CONFLICT, TEMPLATES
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


_TEMPLATE_RULES: Optional[tuple[tuple[re.Pattern[str], str], ...]] = None


def _template_rules() -> tuple[tuple[re.Pattern[str], str], ...]:
    """Compile the template catalog once, longest literal prefix first.

    A template is the English sentence an f-string (or `%`/`format` call) renders, with `{}` where
    the values were interpolated. Matching is anchored and non-greedy, and the longest literal
    prefixes win, so `Unable to open {}` is tried before the looser `Unable to {}`.
    """
    global _TEMPLATE_RULES
    if _TEMPLATE_RULES is None:
        compiled: list[tuple[int, re.Pattern[str], str]] = []
        for english, localized in TEMPLATES.items():
            parts = re.split(r"\{\}", re.escape(english).replace(r"\{\}", "{}"))
            pattern = "^" + "(.+?)".join(parts) + "$"
            literal = len(parts[0])
            compiled.append((literal, re.compile(pattern, re.S), localized))
        compiled.sort(key=lambda item: item[0], reverse=True)
        _TEMPLATE_RULES = tuple((pattern, localized) for _, pattern, localized in compiled)
    return _TEMPLATE_RULES


def render_template(text: object) -> Optional[str]:
    """Return the Vietnamese rendering of a templated message, or `None` when no template fits."""
    if not isinstance(text, str) or not text:
        return None
    for pattern, localized in _template_rules():
        match = pattern.match(text)
        if match:
            try:
                return localized.format(*match.groups())
            except (IndexError, KeyError):
                continue
    return None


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


def _rule_rendering(text: str) -> Optional[str]:
    """Return the hand-written rule rendering for `text`, or `None` when no rule matches."""
    for pattern, build in _RULES:
        match = pattern.match(text)
        if match:
            return build(match)
    return None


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
    # Hand-written rules win over the template catalog: they were the established wording for
    # these shapes before templates existed, so `3 of 5 files failed` keeps its original rendering.
    text = _rule_rendering(text) or render_template(text) or text
    for english, localized in _SEGMENTS:
        if english in text:
            text = text.replace(english, localized)
    return text
