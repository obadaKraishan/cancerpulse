"""The dataset's cover image, drawn by code (standard library only).

560 by 280 pixels, the size Kaggle asks for. The name sits in the top left in a small pixel
font. Below it, three lines of invented daily views over a year (three languages, say) cross a
shaded band, a month in which attention rises: what the dataset lets one look at. The numbers
are made up for the drawing; no count from the data is drawn, and there is no logo, ribbon or
mark of any organisation.

``python -m cancerpulse.cover OUT.png`` writes it; the tracked copy is ``cover.png`` next to this
file, and a test checks that this code draws exactly its bytes. Ported from NewsAttention's
``cover.py`` (Apache-2.0, same author): the PNG writer and the pixel font; the drawing is new.
"""

from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path

WIDTH, HEIGHT = 560, 280
TRACKED = Path(__file__).with_name("cover.png")

PAPER = (246, 244, 239)
INK = (33, 37, 41)
RULE = (212, 207, 198)
BAND = (236, 226, 214)
LINES = ((15, 118, 110), (180, 83, 9), (88, 99, 128))

#: 5 by 7 glyphs for the letters of the name.
GLYPHS = {
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "a": ("00000", "00000", "01110", "00001", "01111", "10001", "01111"),
    "n": ("00000", "00000", "10110", "11001", "10001", "10001", "10001"),
    "c": ("00000", "00000", "01110", "10000", "10000", "10001", "01110"),
    "e": ("00000", "00000", "01110", "10001", "11111", "10000", "01110"),
    "r": ("00000", "00000", "10110", "11001", "10000", "10000", "10000"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "u": ("00000", "00000", "10001", "10001", "10001", "10011", "01101"),
    "l": ("01100", "00100", "00100", "00100", "00100", "00100", "01110"),
    "s": ("00000", "00000", "01111", "10000", "01110", "00001", "11110"),
}
NAME = "CancerPulse"
SCALE = 4
LEFT, TOP = 24, 24
DAYS = 364
BAND_DAYS = (273, 304)  # a month of the invented year


def views(series: int, day: int) -> float:
    """Invented daily views: a level, a weekly rhythm, a slow drift, and a rise in the band."""
    level = (60, 38, 22)[series]
    weekly = 4 * math.sin(2 * math.pi * day / 7 + series)
    drift = 6 * math.sin(2 * math.pi * day / DAYS * (1 + series * 0.5))
    rise = 0.0
    if BAND_DAYS[0] <= day <= BAND_DAYS[1] + 10:
        t = (day - BAND_DAYS[0]) / (BAND_DAYS[1] - BAND_DAYS[0])
        rise = (28, 16, 9)[series] * math.exp(-((t - 0.25) ** 2) / 0.08)
    return level + weekly + drift + rise


def canvas() -> list[bytearray]:
    rows = [bytearray(PAPER * WIDTH) for _ in range(HEIGHT)]

    def fill(x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int]) -> None:
        for y in range(max(0, y0), min(HEIGHT, y1)):
            row = rows[y]
            for x in range(max(0, x0), min(WIDTH, x1)):
                row[3 * x : 3 * x + 3] = bytes(color)

    base_y, top_y = HEIGHT - 26, 96
    plot_w = WIDTH - 2 * LEFT

    def px(day: int) -> int:
        return LEFT + round(day * plot_w / (DAYS - 1))

    fill(px(BAND_DAYS[0]), top_y - 8, px(BAND_DAYS[1]) + 1, base_y, BAND)
    peak = max(views(s, d) for s in range(3) for d in range(DAYS))
    for s in range(2, -1, -1):
        prev = None
        for d in range(DAYS):
            y = base_y - round((base_y - top_y) * views(s, d) / peak)
            x = px(d)
            if prev is not None:
                lo, hi = sorted((prev[1], y))
                fill(x - 1, lo - 1, x + 1, hi + 1, LINES[s])
            prev = (x, y)
    fill(LEFT, base_y, WIDTH - LEFT, base_y + 1, RULE)
    for m in range(13):
        x = px(min(round(m * DAYS / 12), DAYS - 1))
        fill(x, base_y + 1, x + 1, base_y + 5, RULE)

    x = LEFT
    for ch in NAME:
        for gy, line in enumerate(GLYPHS[ch]):
            for gx, bit in enumerate(line):
                if bit == "1":
                    ppx, ppy = x + gx * SCALE, TOP + gy * SCALE
                    fill(ppx, ppy, ppx + SCALE, ppy + SCALE, INK)
        x += 6 * SCALE
    fill(LEFT, TOP + 8 * SCALE + 10, LEFT + 6 * SCALE * len(NAME) - SCALE, TOP + 8 * SCALE + 12,
         RULE)  # fmt: skip
    return rows


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def render() -> bytes:
    """The PNG file's bytes."""
    raw = b"".join(b"\x00" + bytes(row) for row in canvas())
    ihdr = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw, 9))
        + _chunk(b"IEND", b"")
    )


def write_png(path: Path | str) -> Path:
    path = Path(path)
    path.write_bytes(render())
    return path


def png_size(path: Path | str) -> tuple[int, int]:
    """Width and height from a PNG file's header."""
    data = Path(path).read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError(f"{path} is not a PNG file")
    return struct.unpack(">II", data[16:24])


if __name__ == "__main__":  # pragma: no cover
    write_png(sys.argv[1] if len(sys.argv) > 1 else TRACKED)
