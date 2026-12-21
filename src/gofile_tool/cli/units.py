"""Exact human-readable byte quantities and finite duration arguments."""

import argparse
import re
from decimal import Decimal, localcontext


def quantity(value: str, units: dict[str, int], label: str) -> Decimal:
    """Parse a decimal number with one of `units` as its suffix and return the product."""
    match = re.fullmatch(
        r"\s*((?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?)\s*([A-Za-z/]*)\s*", value
    )
    if not match or len(value) > 128:
        raise argparse.ArgumentTypeError(f"Invalid {label}")
    suffix = match[2].lower()
    if suffix not in units:
        raise argparse.ArgumentTypeError(f"Unknown {label} unit")
    with localcontext() as context:
        context.prec = 512
        return Decimal(match[1]) * units[suffix]


def _bytes(value: str) -> Decimal:
    units = {"": 1, "b": 1}
    for power, prefix in enumerate(("k", "m", "g", "t"), 1):
        units[prefix + "b"] = 1000**power
        units[prefix + "ib"] = 1024**power
    return quantity(value, units, "byte size (B, KB, MB, GB, KiB, MiB, GiB)")


def byte_size(value: str) -> int:
    """Parse a byte size such as `10MiB` and require a whole number of bytes."""
    amount = _bytes(value)
    if amount != amount.to_integral_value():
        raise argparse.ArgumentTypeError("Byte size must resolve to whole bytes")
    return int(amount)


def byte_rate(value: str) -> float:
    """Parse a byte rate such as `10MiB/s` and return bytes per second."""
    return float(_bytes(value.removesuffix("/s")))


def duration(value: str) -> float:
    """Parse a duration such as `30m` and return seconds."""
    try:
        return float(
            quantity(
                value, {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}, "duration (s, m, h, d)"
            )
        )
    except argparse.ArgumentTypeError:
        # Name the offending value: argparse's `-tui` cluster error otherwise hides it.
        raise argparse.ArgumentTypeError(f"Invalid duration {value!r} (use s, m, h, d)") from None
