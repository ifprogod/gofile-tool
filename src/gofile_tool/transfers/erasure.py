"""Pure-Python GF(2^8) Cauchy Reed-Solomon erasure coding.

`bytes.translate` C lookup tables and big-integer bulk XOR let multi-megabyte stripes encode and
heal at hundreds of MiB/s without native extensions.
"""

from collections.abc import Sequence
from typing import Optional

from gofile_tool.errors import GofileError

MAX_TOTAL_SHARDS = 255
MAX_DATA_SHARDS = 128
MAX_PARITY_SHARDS = 64

_PRIM_POLY = 0x11D
_EXP = [0] * 512
_LOG = [0] * 256


def _init_tables() -> tuple[bytes, ...]:
    val = 1
    for i in range(255):
        _EXP[i] = val
        _LOG[val] = i
        val <<= 1
        if val & 0x100:
            val ^= _PRIM_POLY
    for i in range(255, 512):
        _EXP[i] = _EXP[i - 255]
    tables: list[bytes] = [bytes(256)]
    for a in range(1, 256):
        la = _LOG[a]
        row = bytearray(256)
        for b in range(1, 256):
            row[b] = _EXP[la + _LOG[b]]
        tables.append(bytes(row))
    return tuple(tables)


_MUL_TABLES = _init_tables()


def gf_mul(a: int, b: int) -> int:
    """Multiply two elements in GF(2^8)."""
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def gf_inv(a: int) -> int:
    """Multiplicative inverse of non-zero `a` in GF(2^8)."""
    if a == 0:
        raise GofileError("INVALID_INPUT", "GF(2^8) division by zero")
    return _EXP[255 - _LOG[a]]


def _xor_bytes(lhs: bytes, rhs: bytes) -> bytes:
    if not lhs:
        return b""
    return (int.from_bytes(lhs, "big") ^ int.from_bytes(rhs, "big")).to_bytes(len(lhs), "big")


def _build_encoding_matrix(data_shards: int, parity_shards: int) -> list[list[int]]:
    """Build systematic `[I_k ; C_{m x k}]` Cauchy MDS generator matrix over GF(2^8)."""
    matrix: list[list[int]] = []
    for r in range(data_shards):
        ident_row = [0] * data_shards
        ident_row[r] = 1
        matrix.append(ident_row)
    for p in range(parity_shards):
        y = p
        x_base = parity_shards
        matrix.append([gf_inv(y ^ (x_base + c)) for c in range(data_shards)])
    return matrix


def _validate_dimensions(data_shards: int, parity_shards: int) -> None:
    if (
        type(data_shards) is not int
        or type(parity_shards) is not int
        or not 1 <= data_shards <= MAX_DATA_SHARDS
        or not 1 <= parity_shards <= MAX_PARITY_SHARDS
        or data_shards + parity_shards > MAX_TOTAL_SHARDS
    ):
        raise GofileError(
            "INVALID_INPUT",
            f"Invalid Reed-Solomon shard counts: data={data_shards}, parity={parity_shards}",
        )


def _invert_matrix(matrix: list[list[int]]) -> list[list[int]]:
    """Invert an `n x n` matrix over GF(2^8) via Gauss-Jordan elimination."""
    n = len(matrix)
    aug = [[*row, *(1 if i == j else 0 for j in range(n))] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = col
        while pivot < n and aug[pivot][col] == 0:
            pivot += 1
        if pivot == n:
            raise GofileError("INTEGRITY_ERROR", "Singular Reed-Solomon decoding matrix")
        if pivot != col:
            aug[col], aug[pivot] = aug[pivot], aug[col]
        inv_p = gf_inv(aug[col][col])
        aug[col] = [gf_mul(v, inv_p) for v in aug[col]]
        for r in range(n):
            if r != col and aug[r][col] != 0:
                factor = aug[r][col]
                aug[r] = [aug[r][c] ^ gf_mul(factor, aug[col][c]) for c in range(2 * n)]
    return [row[n:] for row in aug]


def _linear_combination(blocks: Sequence[bytes], coeffs: Sequence[int], block_len: int) -> bytes:
    acc = bytes(block_len)
    for block, coeff in zip(blocks, coeffs):
        if coeff == 1:
            acc = _xor_bytes(acc, block)
        elif coeff != 0:
            acc = _xor_bytes(acc, block.translate(_MUL_TABLES[coeff]))
    return acc


def rs_encode(data_blocks: Sequence[bytes], parity_shards: int) -> list[bytes]:
    """Compute `parity_shards` equal-length Reed-Solomon parity blocks for `data_blocks`."""
    data_shards = len(data_blocks)
    _validate_dimensions(data_shards, parity_shards)
    shard_len = len(data_blocks[0])
    if any(len(b) != shard_len for b in data_blocks):
        raise GofileError("INVALID_INPUT", "All Reed-Solomon data shards must have equal byte size")
    gen = _build_encoding_matrix(data_shards, parity_shards)
    return [
        _linear_combination(data_blocks, gen[data_shards + p], shard_len)
        for p in range(parity_shards)
    ]


def rs_reconstruct(
    shards: Sequence[Optional[bytes]], data_shards: int, parity_shards: int
) -> list[bytes]:
    """Reconstruct all `data_shards` blocks from `shards` (`len == data_shards + parity_shards`)."""
    _validate_dimensions(data_shards, parity_shards)
    if len(shards) != data_shards + parity_shards:
        raise GofileError("INVALID_INPUT", "Shard sequence length does not match k + m")
    present = [(idx, s) for idx, s in enumerate(shards) if s is not None]
    if len(present) < data_shards:
        raise GofileError(
            "INTEGRITY_ERROR",
            f"Insufficient intact shards to reconstruct ({len(present)} < {data_shards})",
        )
    shard_len = len(present[0][1])
    if any(len(blk) != shard_len for _, blk in present):
        raise GofileError("INVALID_INPUT", "Present Reed-Solomon shards have mismatched sizes")

    # Fast path when all data shards are already intact:
    data_only = [shards[i] for i in range(data_shards)]
    if all(b is not None for b in data_only):
        return [b for b in data_only if b is not None]

    chosen = present[:data_shards]
    chosen_blocks = [blk for _, blk in chosen]
    gen = _build_encoding_matrix(data_shards, parity_shards)
    submatrix = [gen[idx] for idx, _ in chosen]
    inv = _invert_matrix(submatrix)

    reconstructed: list[bytes] = []
    for d_idx in range(data_shards):
        existing = shards[d_idx]
        if existing is not None:
            reconstructed.append(existing)
        else:
            reconstructed.append(_linear_combination(chosen_blocks, inv[d_idx], shard_len))
    return reconstructed
