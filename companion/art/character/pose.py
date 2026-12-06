"""A ``Pose`` (what one frame shows) and the builder that layers the parts into it."""

from __future__ import annotations

from dataclasses import dataclass, field

from pixelart import Canvas, Grid

from character.hair import BACK, HEADS
from character.palette import SIZE
from character.parts import (
    ARMS,
    EYE_L,
    EYE_R,
    EYE_Y,
    EYES,
    HEAD_X,
    HEAD_Y,
    LEGS,
    LEGS_X,
    LEGS_Y,
    MOUTH_X,
    MOUTH_Y,
    MOUTHS,
    TORSO_X,
    TORSO_Y,
    TORSOS,
    arm_for,
)

# --- frame builder -----------------------------------------------------------------------


@dataclass
class Pose:
    eyes: str = "open"
    mouth: str = "smile"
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
    tick: int = 0  # bed: the frame's place in the loop, for decorations and night effects
    extras: list[tuple[Grid, int, int]] = field(default_factory=list)
    # The look the user chose (ADR-0021 note): set by the generator for each variant sheet.
    hair: str = "tousled"
    style: str = "hoodie"

    def head_at(self) -> tuple[int, int]:
        """Where the head's top-left corner is in this frame."""
        if self.bed:
            return HEAD_X, 12 + self.head_dy
        return HEAD_X, HEAD_Y + self.head_dy + self.body_dy

    def arms(self) -> list[tuple[Grid, int, int, bool]]:
        """The arms of this frame: (art, x, y, flipped)."""
        out = []
        for name, flip, dx, dy in (
            (self.left, False, self.left_dx, self.left_dy),
            (self.right, True, 0, self.right_dy),
        ):
            if name:
                x, y, _ = ARMS[name]
                out.append((arm_for(name, self.style), x + dx, y + dy + self.body_dy, flip))
        return out


def stamp_hair_back(cv: Canvas, p: Pose) -> None:
    """Hair that falls behind the head and body (long hair, a ponytail); stamped first."""
    back = BACK.get(p.hair)
    if back:
        cv.stamp(back, *p.head_at())


def in_front(p: Pose) -> list[bool]:
    """Pixels where this frame's arms or props are: they stay in front of every layer."""
    cv = Canvas(SIZE, SIZE)
    for art, x, y, flip in [] if p.bed else p.arms():
        cv.stamp(art, x, y, flip=flip)
    for art, x, y in p.extras:
        cv.stamp(art, x, y)
    return [k is not None for k in cv.keys]


def cut_in_front(cv: Canvas, p: Pose) -> None:
    """Clear a layer's pixels wherever this frame's arms or props are."""
    mask = in_front(p)
    cv.keys = [None if mask[i] else k for i, k in enumerate(cv.keys)]


def stamp_face(cv: Canvas, p: Pose) -> None:
    """The head in the chosen hairstyle, with this frame's eyes and mouth."""
    hx, hy = p.head_at()
    cv.stamp(HEADS[p.hair], hx, hy)
    cv.stamp(EYES[p.eyes], hx + EYE_L, hy + EYE_Y)
    cv.stamp(EYES[p.eyes], hx + EYE_R, hy + EYE_Y)
    cv.stamp(MOUTHS[p.mouth], hx + MOUTH_X, hy + MOUTH_Y)


def build_body(p: Pose) -> Canvas:
    """Compose one 48x48 frame of the standing character."""
    cv = Canvas(SIZE, SIZE)
    stamp_hair_back(cv, p)
    cv.stamp(LEGS, LEGS_X, LEGS_Y)
    if p.tap:
        cv.shift_region(LEGS_X + 13, LEGS_Y + 8, LEGS_X + 23, LEGS_Y + 11, -1)
        cv.stamp(["KPPPPPPK"], LEGS_X + 13, LEGS_Y + 7)
    if p.tap_left:
        cv.shift_region(LEGS_X + 1, LEGS_Y + 8, LEGS_X + 11, LEGS_Y + 11, -1)
        cv.stamp(["KPPPPPPK"], LEGS_X + 3, LEGS_Y + 7)
    cv.stamp(TORSOS[p.style], TORSO_X, TORSO_Y + p.body_dy)
    stamp_face(cv, p)
    for art, x, y, flip in p.arms():
        cv.stamp(art, x, y, flip=flip)
    for art, x, y in p.extras:
        cv.stamp(art, x, y)
    finish(cv)
    return cv


# Finishing pass. Outline pixels on the silhouette take a dark tint of the material they
# wrap (selective outline), and fills catch a 1px highlight where light from the top left
# meets their edge. Faces and props keep their crisp dark lines. Every recolourable part has
# its own outline and highlight keys, so changing one colour never changes another part.
OUTLINE_FOR = {
    "H": "O", "h": "O", "L": "O",
    "S": "m", "s": "m",
    "J": "Z", "j": "Z", "A": "Z", "a": "Z",
    "C": "6", "c": "6",
    "d": "8", "z": "8",
    "P": "9", "p": "9",
    "W": "7", "G": "7",
}  # fmt: skip
HIGHLIGHT_FOR = {"H": "L", "C": "5", "J": "q", "A": "q", "S": "o", "P": "n"}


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
                    # ties go to the first neighbour (right, left, below, above), not to set order
                    cv.keys[y * w + x] = max(dict.fromkeys(fills), key=fills.count)
            elif key in HIGHLIGHT_FOR:
                up, left = at(x, y - 1), at(x - 1, y)
                if (up in (None, "K") and left in (None, "K")) or (up is None and left == key):
                    cv.keys[y * w + x] = HIGHLIGHT_FOR[key]
