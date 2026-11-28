"""The legacy bootclock generator documented in telemetryd 2.4.8 release notes."""

from __future__ import annotations

MASK64 = (1 << 64) - 1
MULTIPLIER = 2685821657736338717


class XorShift64Star:
    """xorshift64* with little-endian output serialization."""

    def __init__(self, seed: int) -> None:
        self.state = seed & MASK64

    def next_u64(self) -> int:
        x = self.state
        x ^= x >> 12
        x ^= (x << 25) & MASK64
        x ^= x >> 27
        self.state = x & MASK64
        return (self.state * MULTIPLIER) & MASK64

    def bytes(self, length: int) -> bytes:
        if length < 0:
            raise ValueError("length cannot be negative")
        output = bytearray()
        while len(output) < length:
            output.extend(self.next_u64().to_bytes(8, "little"))
        return bytes(output[:length])
