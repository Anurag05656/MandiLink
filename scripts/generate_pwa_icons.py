"""Generate the PWA icons with the Python standard library (no Node build).

Run after changing the brand colours: ``python scripts/generate_pwa_icons.py``.
The artwork is drawn at 4x and averaged down so small icons stay legible.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

GREEN = (31, 92, 58)
CREAM = (250, 248, 243)
AMBER = (224, 160, 48)
SUPERSAMPLE = 4


def _ellipse(x: float, y: float, cx: float, cy: float, rx: float, ry: float, angle: float) -> bool:
    dx, dy = x - cx, y - cy
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    rotated_x = dx * cos_a + dy * sin_a
    rotated_y = -dx * sin_a + dy * cos_a
    return (rotated_x / rx) ** 2 + (rotated_y / ry) ** 2 <= 1


def _pixel(x: float, y: float) -> tuple[int, int, int]:
    """Return the brand colour at a normalised point inside the icon."""
    if (x - 0.5) ** 2 + (y - 0.5) ** 2 > 0.36**2:
        return GREEN
    if abs(x - 0.5) < 0.018 and 0.53 < y < 0.76:
        return GREEN
    if _ellipse(x, y, 0.43, 0.57, 0.11, 0.046, -0.55):
        return GREEN
    if _ellipse(x, y, 0.57, 0.53, 0.11, 0.046, 0.55):
        return GREEN
    if (x - 0.5) ** 2 + (y - 0.4) ** 2 < 0.033**2:
        return AMBER
    return CREAM


def _chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def render(size: int) -> bytes:
    rows = bytearray()
    for y in range(size):
        rows.append(0)  # PNG filter type: none
        for x in range(size):
            totals = [0, 0, 0]
            for sub_y in range(SUPERSAMPLE):
                for sub_x in range(SUPERSAMPLE):
                    colour = _pixel(
                        (x + (sub_x + 0.5) / SUPERSAMPLE) / size,
                        (y + (sub_y + 0.5) / SUPERSAMPLE) / size,
                    )
                    for channel, value in enumerate(colour):
                        totals[channel] += value
            samples = SUPERSAMPLE**2
            rows.extend(value // samples for value in totals)
            rows.append(255)  # fully opaque

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + _chunk(b"IEND", b"")
    )


def main() -> None:
    output = Path(__file__).resolve().parents[1] / "static" / "icons"
    output.mkdir(parents=True, exist_ok=True)
    for size in (192, 512):
        path = output / f"icon-{size}.png"
        path.write_bytes(render(size))
        print(f"{path}: {size}x{size}")


if __name__ == "__main__":
    main()
