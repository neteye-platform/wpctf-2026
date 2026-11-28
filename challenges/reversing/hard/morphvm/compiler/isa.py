"""Author-side specification of the MorphVM ISA (not distributed to players)."""
from __future__ import annotations

import struct

MASK = 0xFFFFFFFF
MAGIC = b"MVMBLOB1"
INSN = struct.Struct('<BBBBI')
OPCODES = (
    'HALT', 'LI', 'READ', 'MOV', 'XOR', 'ADD', 'SUB', 'MUL',
    'ROL', 'ROR', 'OR', 'AND', 'CHECK', 'MORPH', 'JNZ', 'SHL',
)
OP = {name: n for n, name in enumerate(OPCODES)}


def u32(v: int) -> int:
    return v & MASK


def rol(x: int, n: int) -> int:
    n &= 31
    return u32((x << n) | (x >> ((32 - n) & 31)))


def ror(x: int, n: int) -> int:
    n &= 31
    return u32((x >> n) | (x << ((32 - n) & 31)))


def morph(table: list[int], key: int) -> list[int]:
    """Shuffle physical-opcode -> semantic-opcode mapping with xorshift32."""
    table = table.copy()
    x = u32(key ^ 0x9E3779B9)
    for i in range(15, 0, -1):
        x = u32(x ^ u32(x << 13))
        x = u32(x ^ (x >> 17))
        x = u32(x ^ u32(x << 5))
        j = x % (i + 1)
        table[i], table[j] = table[j], table[i]
    return table


def do_binary(op: str, a: int, b: int) -> int:
    if op == 'XOR':
        return a ^ b
    if op == 'ADD':
        return u32(a + b)
    if op == 'SUB':
        return u32(a - b)
    if op == 'MUL':
        return u32(a * b)
    if op == 'OR':
        return a | b
    if op == 'AND':
        return a & b
    raise ValueError(op)
