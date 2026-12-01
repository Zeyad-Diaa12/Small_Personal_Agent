"""A ``Pose`` (what one frame shows) and the builder that layers the parts into it."""

from __future__ import annotations

from dataclasses import dataclass, field

from pixelart import RGB, Canvas, Grid

from character.palette import OUTFITS, PALETTE, SIZE
from character.parts import (
    ARMS,
    EYE_L,
    EYE_R,
    EYE_Y,
    EYES,
    GLASSES,
    HEAD,
    HEAD_X,
    HEAD_Y,
    LEGS,
    LEGS_X,
    LEGS_Y,
    MOUTH_X,
    MOUTH_Y,
    MOUTHS,
    TORSO,
    TORSO_X,
    TORSO_Y,
)

# --- frame builder -----------------------------------------------------------------------


@dataclass
class Pose:
    outfit: str = "hoodie"
    eyes: str = "open"
    mouth: str = "smile"
    glasses: bool = False
    left: str | None = "pocket"  # arm on the left of the screen
    right: str | None = "pocket"  # arm on the right of the screen
    left_dx: int = 0
    left_dy: int = 0
    right_dy: int = 0
    head_dy: int = 0
    body_dy: int = 0
    tap: bool = False  # right foot lifted
    tap_left: bool = False  # left foot lifted
    bed: bool = False  # tucked into bed (sleep scene)
    breathe: int = 0  # bed: blanket raised by this many pixels
    extras: list[tuple[Grid, int, int]] = field(default_factory=list)


def build_body(p: Pose) -> tuple[Canvas, dict[str, RGB]]:
    """Compose one 48x48 frame of the standing character, with the palette for its outfit."""
    cv = Canvas(SIZE, SIZE)
    cv.stamp(LEGS, LEGS_X, LEGS_Y)
    if p.tap:
        cv.shift_region(LEGS_X + 13, LEGS_Y + 8, LEGS_X + 23, LEGS_Y + 11, -1)
        cv.stamp(["KPPPPPPK"], LEGS_X + 13, LEGS_Y + 7)
    if p.tap_left:
        cv.shift_region(LEGS_X + 1, LEGS_Y + 8, LEGS_X + 11, LEGS_Y + 11, -1)
        cv.stamp(["KPPPPPPK"], LEGS_X + 3, LEGS_Y + 7)
    cv.stamp(TORSO, TORSO_X, TORSO_Y + p.body_dy)

    hx, hy = HEAD_X, HEAD_Y + p.head_dy + p.body_dy
    cv.stamp(HEAD, hx, hy)
    cv.stamp(EYES[p.eyes], hx + EYE_L, hy + EYE_Y)
    cv.stamp(EYES[p.eyes], hx + EYE_R, hy + EYE_Y)
    cv.stamp(MOUTHS[p.mouth], hx + MOUTH_X, hy + MOUTH_Y)
    if p.glasses:
        cv.stamp(GLASSES, hx + 8, hy + 11)

    arms = ((p.left, False, p.left_dx, p.left_dy), (p.right, True, 0, p.right_dy))
    for name, flip, dx, dy in arms:
        if name:
            x, y, art = ARMS[name]
            cv.stamp(art, x + dx, y + dy + p.body_dy, flip=flip)

    for art, x, y in p.extras:
        cv.stamp(art, x, y)

    finish(cv)
    palette = {**PALETTE, **OUTFITS[p.outfit]}
    return cv, palette


# Finishing pass. Outline pixels on the silhouette take a dark tint of the material they
# wrap (selective outline), and fills catch a 1px highlight where light from the top left
# meets their edge. Faces and props keep their crisp dark lines.
OUTLINE_FOR = {
    "H": "O", "h": "O", "L": "O",
    "S": "m", "s": "m", "B": "m",
    "C": "Z", "c": "Z", "J": "Z", "j": "Z", "A": "Z", "a": "Z", "Q": "Z", "z": "Z",
    "W": "Z", "G": "Z",
}  # fmt: skip
HIGHLIGHT_FOR = {"H": "L", "C": "q", "J": "q", "A": "q", "S": "o", "P": "n"}


def finish(cv: Canvas) -> None:
    w, h = cv.width, cv.height
    src = list(cv.keys)

    def at(x: int, y: int) -> str | None:
        return src[y * w + x] if 0 <= x < w and 0 <= y < h else None

    for y in range(h):
        for x in range(w):
            key = src[y * w + x]
            if key == "K":
                around = [at(x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
                if None not in around:
                    continue  # interior line (eyes, seams): keep it dark
                fills = [OUTLINE_FOR[k] for k in around if k in OUTLINE_FOR]
                if fills:
                    cv.keys[y * w + x] = max(set(fills), key=fills.count)
            elif key in HIGHLIGHT_FOR:
                up, left = at(x, y - 1), at(x - 1, y)
                if (up in (None, "K") and left in (None, "K")) or (up is None and left == key):
                    cv.keys[y * w + x] = HIGHLIGHT_FOR[key]
