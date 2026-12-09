"""`docs/reference/limits.md` must match the numeric constants of the runtime package."""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

ROOT = Path(__file__).resolve().parents[3]
RUNTIME = ROOT / "src" / "gofile_tool"
PAGE = ROOT / "docs" / "reference" / "limits.md"

_ROW = re.compile(r"^\| `([A-Za-z_][A-Za-z0-9_]*)` \| ([^|]+?) \| `([a-z0-9_/]+\.py)` \| (.+?) \|$")
_VALUE = re.compile(r"^([\d,]+(?:\.\d+)?)\s*(KiB|MiB|GiB|s)?(?:/s)?$")
_UNITS = {"KiB": 1 << 10, "MiB": 1 << 20, "GiB": 1 << 30}
_CAP_NAME = re.compile(r"^(MAX_|MIN_|DEFAULT_MAX_)")
_REQUIRED = (
    ("transfers/erasure.py", "MAX_TOTAL_SHARDS"),
    ("transfers/erasure.py", "MAX_DATA_SHARDS"),
    ("transfers/erasure.py", "MAX_PARITY_SHARDS"),
)

Number = Union[int, float]


def _parse_value(raw: str) -> Number:
    match = _VALUE.match(raw.strip())
    assert match is not None, f"unsupported documented value: {raw!r}"
    digits, unit = match.groups()
    plain = digits.replace(",", "")
    number: Number = float(plain) if "." in plain else int(plain)
    if unit is None:
        return number
    if unit == "s":
        return float(number)
    return int(number) * _UNITS[unit]


def _documented_rows() -> List[Tuple[str, str, Number]]:
    rows: List[Tuple[str, str, Number]] = []
    for line in PAGE.read_text(encoding="utf-8").splitlines():
        match = _ROW.match(line)
        if match is None:
            continue
        name, raw_value, module, _effect = match.groups()
        rows.append((module, name, _parse_value(raw_value)))
    return rows


def _evaluate(node: ast.AST, scope: Dict[str, Number]) -> Optional[Number]:
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return value
    if isinstance(node, ast.Name):
        return scope.get(node.id)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        operand = _evaluate(node.operand, scope)
        if operand is None:
            return None
        return operand if isinstance(node.op, ast.UAdd) else -operand
    if isinstance(node, ast.BinOp):
        left = _evaluate(node.left, scope)
        right = _evaluate(node.right, scope)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.FloorDiv):
            return left // right
        if isinstance(node.op, ast.LShift):
            return left << right
        if isinstance(node.op, ast.RShift):
            return left >> right
        if isinstance(node.op, ast.Pow) and isinstance(right, int) and 0 <= right <= 64:
            return left**right
    return None


def _module_constants(path: Path) -> Dict[str, Number]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    constants: Dict[str, Number] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [target.id for target in node.targets if isinstance(target, ast.Name)]
            value = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.value is not None
        ):
            targets = [node.target.id]
            value = node.value
        else:
            continue
        number = _evaluate(value, constants)
        if number is None:
            continue
        for name in targets:
            constants[name] = number
    return constants


def test_documented_limits_match_the_runtime_constants() -> None:
    rows = _documented_rows()
    assert rows, "the limits reference must document at least one constant"
    cache: Dict[str, Dict[str, Number]] = {}
    mismatches: List[str] = []
    for module, name, documented in rows:
        if module not in cache:
            cache[module] = _module_constants(RUNTIME / module)
        actual = cache[module].get(name)
        if actual != documented:
            mismatches.append(f"{module}:{name} documented {documented!r}, source {actual!r}")
    assert mismatches == []


def test_documented_limits_are_unique_and_cover_the_shard_ceiling() -> None:
    keys = [(module, name) for module, name, _ in _documented_rows()]
    assert len(keys) == len(set(keys))
    for key in _REQUIRED:
        assert key in keys, key


def test_every_cap_constant_is_documented() -> None:
    documented = {(module, name) for module, name, _ in _documented_rows()}
    missing: List[str] = []
    for path in sorted(RUNTIME.rglob("*.py")):
        module = path.relative_to(RUNTIME).as_posix()
        for name in _module_constants(path):
            if _CAP_NAME.match(name) and (module, name) not in documented:
                missing.append(f"{module}:{name}")
    assert missing == []
