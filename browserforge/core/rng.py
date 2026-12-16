"""A small seedable generator whose draws are the same in Python and TypeScript.

xoshiro128** on 32-bit words, seeded through a 32-bit mix. Every operation is masked to 32 bits,
so `Rng(seed).random()` returns the same doubles as the TypeScript twin, and a seeded generator
draws the same fingerprints in both languages.
"""

import os
from typing import Optional

_MASK = 0xFFFFFFFF
_TWO_32 = 4294967296.0


def _mix32(z: int) -> int:
    z &= _MASK
    z = ((z ^ (z >> 16)) * 0x21F0AAAD) & _MASK
    z = ((z ^ (z >> 15)) * 0x735A2D97) & _MASK
    return z ^ (z >> 15)


def _rotl(x: int, k: int) -> int:
    return ((x << k) | (x >> (32 - k))) & _MASK


MAX_SEED = 2**53 - 1


class Rng:
    """xoshiro128**. `seed` is an integer in [0, 2**53); None seeds from the OS."""

    __slots__ = ('_s',)

    def __init__(self, seed: Optional[int] = None) -> None:
        if seed is None:
            seed = int.from_bytes(os.urandom(7), 'little') & MAX_SEED
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= MAX_SEED:
            raise ValueError(f'seed must be an integer from 0 to 2**53 - 1, not {seed!r}')
        lo, hi = seed & _MASK, (seed >> 32) & _MASK
        s = [
            _mix32(lo + (i + 1) * 0x9E3779B9) ^ _mix32(hi ^ ((i + 1) * 0x632BE5AB & _MASK)) for i in range(4)
        ]
        if not any(s):
            s[0] = 1
        self._s = s

    def next_u32(self) -> int:
        s = self._s
        result = (_rotl((s[1] * 5) & _MASK, 7) * 9) & _MASK
        t = (s[1] << 9) & _MASK
        s[2] ^= s[0]
        s[3] ^= s[1]
        s[1] ^= s[2]
        s[0] ^= s[3]
        s[2] ^= t
        s[3] = _rotl(s[3], 11)
        return result

    def random(self) -> float:
        """A double in [0, 1), in steps of 2**-32."""
        return self.next_u32() / _TWO_32

    def below(self, n: int) -> int:
        """An integer in [0, n)."""
        return int(self.random() * n)
