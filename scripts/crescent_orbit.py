"""Render orbit.svg: the orbital terminal with a rotating ASCII crescent.

The crescent uses the Turkish flag proportions (outer circle 0.5G, inner circle
0.4G, centres 0.0625G apart), extruded into a thin slab and spun around the
vertical axis. The rest of the terminal is copied from profile-scan.svg.
Animations are plain CSS, so the SVG starts playing on its own in a README.
"""

import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "profile-scan.svg"
OUT = ROOT / "orbit.svg"

FRAMES = 24
SPIN_SECONDS = 6
COLS, ROWS = 43, 24
X0, Y0, LINE = 29, 57, 9  # Y0 centres the crescent between the dividers at y=42 and y=281
RAMP = ".,:;-~=+*#%@"
COLOR = "#f2f5f3"  # the flag's crescent is white

OUTER_R = 1.0
INNER_R = 0.8  # 0.4G / 0.5G
INNER_D = 0.25  # 0.0625G / 0.25G
HALF_T = 0.11
TILT = 0.32  # radians, so the slab reads as 3D
LIGHT = (-2.2, 1.8, 3.2)
SCALE_Y = 10.4  # rows per unit radius
SCALE_X = SCALE_Y * LINE / 6.6  # monospace 11px is ~6.6px wide
SHIFT_X = 0.1  # centre the crescent's visual mass


def in_crescent(x: float, y: float) -> bool:
    return x * x + y * y <= OUTER_R**2 and (x - INNER_D) ** 2 + y * y >= INNER_R**2


def surface_points():
    """(point, normal) samples on the slab: both faces and both walls."""
    step = 0.012
    n = int(2 / step) + 1
    for i in range(n):
        x = -1 + i * step
        for j in range(n):
            y = -1 + j * step
            if in_crescent(x, y):
                yield (x, y, HALF_T), (0.0, 0.0, 1.0)
                yield (x, y, -HALF_T), (0.0, 0.0, -1.0)
    for k in range(720):
        a = 2 * math.pi * k / 720
        ca, sa = math.cos(a), math.sin(a)
        ox, oy = OUTER_R * ca, OUTER_R * sa
        ix, iy = INNER_D + INNER_R * ca, INNER_R * sa
        for z in (-HALF_T, -HALF_T / 2, 0.0, HALF_T / 2, HALF_T):
            if (ox - INNER_D) ** 2 + oy * oy >= INNER_R**2:
                yield (ox, oy, z), (ca, sa, 0.0)
            if ix * ix + iy * iy <= OUTER_R**2:
                yield (ix, iy, z), (-ca, -sa, 0.0)


SAMPLES = list(surface_points())


def rotate(v, yaw: float):
    x, y, z = v
    x, z = x * math.cos(yaw) + z * math.sin(yaw), -x * math.sin(yaw) + z * math.cos(yaw)
    y, z = y * math.cos(TILT) - z * math.sin(TILT), y * math.sin(TILT) + z * math.cos(TILT)
    return x, y, z


def render_frame(yaw: float) -> list[str]:
    zbuf = [[-1e9] * COLS for _ in range(ROWS)]
    grid = [[" "] * COLS for _ in range(ROWS)]
    for p, n in SAMPLES:
        px, py, pz = rotate((p[0] + SHIFT_X, p[1], p[2]), yaw)
        nx, ny, nz = rotate(n, yaw)
        c = round(COLS / 2 + px * SCALE_X)
        r = round(ROWS / 2 - py * SCALE_Y)
        if not (0 <= c < COLS and 0 <= r < ROWS) or pz <= zbuf[r][c]:
            continue
        zbuf[r][c] = pz
        lx, ly, lz = LIGHT[0] - px, LIGHT[1] - py, LIGHT[2] - pz
        ll = math.sqrt(lx * lx + ly * ly + lz * lz)
        lum = (nx * lx + ny * ly + nz * lz) / ll
        if nz < 0:  # facing away: still draw, dimly, so the edge-on frames don't vanish
            lum = max(lum, 0.0) * 0.5
        lum = max(0.0, min(1.0, 0.12 + 0.88 * lum))
        grid[r][c] = RAMP[min(len(RAMP) - 1, int(lum * len(RAMP)))]
    return ["".join(row) for row in grid]


def frame_svg(index: int, rows: list[str]) -> str:
    spans = "".join(
        f'<tspan x="{X0}" y="{Y0 + LINE * i}">{row}</tspan>' for i, row in enumerate(rows)
    )
    delay = SPIN_SECONDS * index / FRAMES
    return (
        f'<text class="frame f{index}" style="animation-delay:-{delay:g}s" '
        f'xml:space="preserve">{spans}</text>'
    )


def build() -> str:
    svg = TEMPLATE.read_text(encoding="utf-8")
    frames = "".join(frame_svg(i, render_frame(2 * math.pi * i / FRAMES)) for i in range(FRAMES))
    svg, count = re.subn(r'<text class="frame f\d+".*?</text>', "", svg, flags=re.S)
    assert count == FRAMES, count
    marker = '<g class="slide s0"'
    svg = svg.replace(marker, frames + marker, 1)
    # Play for everyone: drop the reduced-motion override that froze the animation.
    svg = re.sub(r"@media\(prefers-reduced-motion:reduce\)\{.*?\}\}", "", svg)
    svg = svg.replace("fill:#8bf6cf", f"fill:{COLOR}")
    svg = svg.replace("rotating ASCII moon", "rotating ASCII crescent")
    return svg


if __name__ == "__main__":
    OUT.write_text(build(), encoding="utf-8", newline="\n")
    print(f"wrote {OUT.name}")
