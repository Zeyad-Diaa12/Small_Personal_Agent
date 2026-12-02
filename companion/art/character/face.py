"""Face options (ADR-0021 note, 2026-12-02): eye shapes, brows, blush, freckles and a beard.

Each option is its own layer, drawn for every frame from that frame's ``Pose`` and stacked on
the body like the front accessories (hands and props stay in front of it).

- **Eye shapes** replace only the open eyes (looking ahead, aside or up). Expression eyes
  (blinking, asleep, happy, dizzy, squinting, wide) stay the same for everyone, so the states
  read the same whatever the look.
- **Brows** sit on the forehead and use the hair's colours. A hairstyle whose fringe covers
  the forehead hides them (``brow_shows``); the companion then leaves the layer out.
- **Blush** is on in the default look. **Freckles** use the skin's darkest shade.
- **The beard** has its own colour slot and leaves the mouth of each frame showing.
"""

from __future__ import annotations

from pixelart import Canvas, Grid

from character.hair import HEADS
from character.palette import SIZE
from character.parts import EYE_L, EYE_R, EYE_Y, MOUTH_X, MOUTH_Y, MOUTHS, _row
from character.pose import Pose, cut_in_front

EYE_SHAPES = ["round", "sleepy", "sparkle"]  # "round" is the body's own eyes
BROWS = ["none", "soft", "bold"]

# Shape -> the body's eyes it replaces -> the new eye (3x4, same box as ``parts.EYES``).
SHAPED_EYES: dict[str, dict[str, Grid]] = {
    "sleepy": {
        "open": ["SSS", "KKK", "w11", "111"],
        "side": ["SSS", "KKK", "11w", "111"],
        "up": ["SSS", "KKK", "w11", "111"],
    },
    "sparkle": {
        "open": ["KKK", "ww1", "w11", "11w"],
        "side": ["KKK", "1ww", "11w", "w11"],
        "up": ["ww1", "w11", "11w", "SSS"],
    },
}

BROW_Y = EYE_Y - 2  # head-local row; one row of skin between brow and lashes
# Style -> (left brow's columns, key). The right brow mirrors the left around the face.
BROW_ART: dict[str, tuple[tuple[int, ...], str]] = {
    "soft": ((10, 11), "h"),
    "bold": ((9, 10, 11), "O"),
}

BLUSH = [(x, 16) for x in (7, 8, 9, 18, 19, 20)]
FRECKLES = [(7, 17), (9, 17), (8, 18), (20, 17), (18, 17), (19, 18)]

# A short full beard along the jaw, head-local from row 17. "2", "3" and "4" are the beard's
# colour slot (base, shadow, outline).
BEARD_Y = 17
BEARD: Grid = [
    _row(3, "42" + "." * 18 + "24"),
    _row(4, "4" + "2" * 18 + "4"),
    _row(5, "4" + "2" * 6 + "3" * 4 + "2" * 6 + "4"),
    _row(6, "4" + "2" * 3 + "3" * 8 + "2" * 3 + "4"),
    _row(7, "4" + "3" * 12 + "4"),
    _row(9, "4" * 10),
]

LAYERS = ["eyes_sleepy", "eyes_sparkle", "blush", "freckles", "beard", "brows_soft", "brows_bold"]


def _mirror_x(x: int) -> int:
    return 27 - x  # heads are 28 wide and symmetric around the face


def brow_shows(hair: str, style: str) -> bool:
    """Whether a brow style is visible on a hairstyle: most of it must land on the forehead."""
    cols, _ = BROW_ART[style]
    row = HEADS[hair][BROW_Y]
    on_skin = sum(row[x] == "S" for x in cols)
    return on_skin * 2 >= len(cols)


def layers(p: Pose) -> dict[str, Canvas]:
    """Every face layer of one frame, cut where hands and props are."""
    out = {name: Canvas(SIZE, SIZE) for name in LAYERS}
    hx, hy = p.head_at()
    for shape, eyes in SHAPED_EYES.items():
        art = eyes.get(p.eyes)
        if art:
            out[f"eyes_{shape}"].stamp(art, hx + EYE_L, hy + EYE_Y)
            out[f"eyes_{shape}"].stamp(art, hx + EYE_R, hy + EYE_Y)
    for x, y in BLUSH:
        out["blush"].put(hx + x, hy + y, "B")
    for x, y in FRECKLES:
        out["freckles"].put(hx + x, hy + y, "m")
    _beard(out["beard"], p, hx, hy)
    for style, (cols, key) in BROW_ART.items():
        for x in cols:
            out[f"brows_{style}"].put(hx + x, hy + BROW_Y, key)
            out[f"brows_{style}"].put(hx + _mirror_x(x), hy + BROW_Y, key)
    for cv in out.values():
        cut_in_front(cv, p)
    return out


def _beard(cv: Canvas, p: Pose, hx: int, hy: int) -> None:
    """The beard, with this frame's mouth (lips, teeth, open mouth) left showing."""
    mouth = MOUTHS[p.mouth]
    for dy, row in enumerate(BEARD):
        y = BEARD_Y + dy
        for x, key in enumerate(row):
            if key == ".":
                continue
            mx, my = x - MOUTH_X, y - MOUTH_Y
            if 0 <= my < len(mouth) and 0 <= mx < len(mouth[my]) and mouth[my][mx] != "S":
                continue
            cv.put(hx + x, hy + y, key)
