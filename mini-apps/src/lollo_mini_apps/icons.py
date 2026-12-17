"""The app icon, drawn on first use so the repo carries no binary files: an
#9ece6a square with four #0b1020 tiles (small apps), full-bleed so it also
works as maskable."""

from __future__ import annotations

from functools import cache

from lollo_common import icons

BG = (0x9E, 0xCE, 0x6A)
FG = (0x0B, 0x10, 0x20)


def _pixel(x: float, y: float) -> tuple[int, int, int]:
    for x0 in (0.26, 0.54):
        for y0 in (0.26, 0.54):
            if x0 <= x <= x0 + 0.20 and y0 <= y <= y0 + 0.20:
                return FG
    return BG


@cache
def png(size: int) -> bytes:
    return icons.png(size, _pixel)
