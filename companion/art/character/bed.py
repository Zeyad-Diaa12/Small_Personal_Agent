"""The bed for the sleep scene, and the frame builder for the character in it."""

from __future__ import annotations

from pixelart import RGB, Canvas, Grid

from character.palette import OUTFITS, PALETTE, SIZE
from character.parts import EYE_L, EYE_R, EYE_Y, EYES, HEAD, HEAD_X, MOUTH_X, MOUTH_Y, MOUTHS
from character.pose import Pose, finish


# --- the bed (sleep scene) ----------------------------------------------------------------
def _box(w: int, h: int, fill: str, *, shade: str | None = None, light: str | None = None) -> Grid:
    """A filled rectangle with a dark outline; optional shaded right column and lit top row."""
    rows = []
    for y in range(h):
        if y in (0, h - 1):
            rows.append("K" * w)
            continue
        inner = [fill] * (w - 2)
        if shade:
            inner[-1] = shade
        if light and y == 1:
            inner = [light] * (w - 2)
        rows.append("K" + "".join(inner) + "K")
    return rows


def _headboard() -> Grid:
    w, h = 34, 16
    rows = _box(w, h, "b", shade="g", light="i")
    out = []
    for y, r in enumerate(rows):
        cells = list(r)
        if 1 < y < h - 1:
            for x in range(6, w - 2, 6):  # planks
                cells[x] = "g"
        out.append("".join(cells))
    out[0] = ".." + out[0][2:-2] + ".."  # rounded top corners
    out[1] = ".K" + out[1][2:-2] + "K."
    return out


def _quilt(w: int, h: int) -> Grid:
    rows = [
        "K" * w,
        "K" + "x" * (w - 2) + "K",
        "K" + "x" * (w - 2) + "K",
        "K" + "K" * (w - 2) + "K",
    ]
    for y in range(h - 5):
        cells = ["u"] * (w - 2)
        for x in range(w - 2):
            if (x + y * 2) % 8 == 0 or (x - y * 2) % 8 == 0:
                cells[x] = "v"  # diamond stitching
        rows.append("K" + "".join(cells) + "K")
    rows.append("K" * w)
    return rows


POST = _box(5, 34, "b", shade="g", light="i")
PILLOW = _box(30, 8, "w", shade="k")
PILLOW[-2] = "K" + "k" * 28 + "K"
QUILT = _quilt(42, 12)
FRAME = _box(44, 4, "b", shade="g", light="i")
BED_LEG = ["KK", "KK"]


def build_bed(p: Pose) -> tuple[Canvas, dict[str, RGB]]:
    """The character asleep in bed: head on the pillow, tucked in up to the chin."""
    cv = Canvas(SIZE, SIZE)
    cv.stamp(POST, 2, 12)
    cv.stamp(POST, 41, 12)
    cv.stamp(_headboard(), 7, 14)
    cv.stamp(PILLOW, 9, 24)
    hx, hy = HEAD_X, 12 + p.head_dy
    cv.stamp(HEAD, hx, hy)
    cv.stamp(EYES[p.eyes], hx + EYE_L, hy + EYE_Y)
    cv.stamp(EYES[p.eyes], hx + EYE_R, hy + EYE_Y)
    cv.stamp(MOUTHS[p.mouth], hx + MOUTH_X, hy + MOUTH_Y)
    cv.stamp(QUILT, 3, 32 - p.breathe)
    if p.breathe:  # keep the quilt's bottom edge on the frame
        cv.stamp(["K" + "u" * 40 + "K"], 3, 43)
    cv.stamp(FRAME, 2, 42)
    cv.stamp(BED_LEG, 3, 46)
    cv.stamp(BED_LEG, 43, 46)
    for art, x, y in p.extras:
        cv.stamp(art, x, y)
    finish(cv)
    return cv, {**PALETTE, **OUTFITS[p.outfit]}
