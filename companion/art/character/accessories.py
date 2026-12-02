"""Accessories the user can add (ADR-0021 note): a cape, a hat, a scarf and glasses.

Each accessory is its own layer, drawn for every frame from that frame's ``Pose``, so it
follows the head, the body bob and the walk. The companion stacks the enabled layers with the
body: the cape's back layer first, then the body, then the front layers in ``FRONT`` order.
Hands and props are in front of an accessory, so a front layer is cut where the frame's arms
and props are. In bed only the hat shows; the rest is under the quilt.

``!``, ``@``, ``#`` and ``$`` are the accessory colour slot (base, shadow, highlight, outline).
"""

from __future__ import annotations

from pixelart import Canvas, Grid

from character.palette import SIZE
from character.parts import GLASSES, TORSO_X, TORSO_Y
from character.pose import Pose

ACCESSORIES = ["cape", "hat", "scarf", "glasses"]
# Layer names in drawing order. "cape_back" goes behind the body; the rest in front of it.
BACK = ["cape_back"]
FRONT = ["scarf", "cape_front", "glasses", "hat"]
LAYERS = {"cape": ["cape_back", "cape_front"], "hat": ["hat"], "scarf": ["scarf"],
          "glasses": ["glasses"]}  # fmt: skip


def _row(start: int, content: str, width: int) -> str:
    row = "." * start + content
    if len(row) > width:
        raise ValueError(f"row too wide: {row!r}")
    return row.ljust(width, ".")


# A knitted beanie with a pom-pom, head-local (28 wide). It covers the hair down to the brim on
# every hairstyle, cowlick included (the generator checks this).
HAT: Grid = [
    _row(13, "$$$", 28),
    _row(12, "$###$", 28),
    _row(12, "$#!!$", 28),
    _row(6, "$$$$$$$$!!$$$$$$$", 28),
    _row(5, "$##!!!!!!!!!!!!!!!!$", 28),
    _row(4, "$#!!!!!!!!!!!!!!!!!!!$", 28),
    _row(3, "$#!!!!!!!!!!!!!!!!!!!!@$", 28),
    _row(2, "$@@@@@@@@@@@@@@@@@@@@@@@@$", 28),
    _row(2, "$@!@!@!@!@!@!@!@!@!@!@!@@$", 28),
    _row(2, "$$$$$$$$$$$$$$$$$$$$$$$$$$", 28),
]
HAT_ROWS = len(HAT) - 1  # head rows the hat covers (its last row is the brim's edge)

# A scarf around the neck with one end hanging down the front, torso-local (24 wide).
SCARF: Grid = [
    _row(0, "", 24),
    _row(6, "$!!!!!!!!!!!$", 24),
    _row(5, "$!@!@!@!@!@!@!$", 24),
    _row(5, "$@@@@@@@@@@@@@$", 24),
    _row(8, "$!!$", 24),
    _row(8, "$!@$", 24),
    _row(8, "$!!$", 24),
    _row(8, "$@!$", 24),
    _row(8, "$#!$", 24),
    _row(8, "$$$$", 24),
    _row(8, "#.#.", 24),
]


def _cape_back() -> Grid:
    """The cape behind the body: from the shoulders to below the knees, widening, with folds."""
    rows = []
    height = 20
    for i in range(height):
        left, right = 10 - i // 5, 37 + i // 5
        width = right - left + 1
        if i == height - 1:
            rows.append(_row(left, "$" * width, SIZE))
            continue
        inner = "".join(
            "#" if x == 1 else "@" if (x - 2) % 6 == 0 and i > 3 else "!" for x in range(width - 2)
        )
        rows.append(_row(left, "$" + inner + "$", SIZE))
    return rows


CAPE_BACK = _cape_back()
CAPE_BACK_Y = TORSO_Y - 1
# The cape's collar on the shoulders, with two gold clasps, torso-local (24 wide).
CAPE_FRONT: Grid = [
    "...$!!!$........$!!!$...",
    "..$!!!!$........$!!!!$..",
    "..$##$YY........YY$##$..",
    "......yy........yy......",
]


def layers(p: Pose) -> dict[str, Canvas]:
    """Every accessory layer of one frame, already cut where hands and props are in front."""
    out = {name: Canvas(SIZE, SIZE) for name in BACK + FRONT}
    hx, hy = p.head_at()
    out["hat"].stamp(HAT, hx, hy)
    if not p.bed:
        ty = TORSO_Y + p.body_dy
        out["cape_back"].stamp(CAPE_BACK, 0, CAPE_BACK_Y + p.body_dy)
        out["cape_front"].stamp(CAPE_FRONT, TORSO_X, ty)
        out["scarf"].stamp(SCARF, TORSO_X, ty)
        out["glasses"].stamp(GLASSES, hx + 8, hy + 11)
    in_front = _in_front(p)
    for name in FRONT:
        cv = out[name]
        cv.keys = [None if in_front[i] else k for i, k in enumerate(cv.keys)]
    return out


def _in_front(p: Pose) -> list[bool]:
    """Pixels where this frame's arms or props are: they stay in front of every accessory."""
    cv = Canvas(SIZE, SIZE)
    for art, x, y, flip in [] if p.bed else p.arms():
        cv.stamp(art, x, y, flip=flip)
    for art, x, y in p.extras:
        cv.stamp(art, x, y)
    return [k is not None for k in cv.keys]
