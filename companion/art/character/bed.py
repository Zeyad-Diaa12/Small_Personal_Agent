"""The bed for the sleep scene, and the frame builder for the character in it.

The bed is three parts. The body sheet holds the pillow, the quilt and the frame. The headboard
and the pattern on the quilt are layers the user picks (ADR-0021 note, 2026-12-06): a headboard
is a back layer behind the body, a quilt pattern a front layer on the quilt. The frame's wood,
the quilt, its pattern and the pillow each have a colour slot.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from pixelart import Canvas, Grid

from character.palette import SIZE
from character.pose import Pose, cut_in_front, finish, stamp_face, stamp_hair_back

QUILT_X, QUILT_Y = 3, 32  # the quilt's top-left corner when the chest is down
FRAME_Y = 42  # the foot of the bed covers everything from here down


# --- shapes ---------------------------------------------------------------------------------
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


def _outlined(mask: list[list[bool]], paint: Callable[[int, int], str]) -> Grid:
    """A filled shape: outline ``K`` where a cell touches the outside, ``paint(x, y)`` inside."""
    h, w = len(mask), len(mask[0])

    def inside(x: int, y: int) -> bool:
        return 0 <= x < w and 0 <= y < h and mask[y][x]

    rows = []
    for y in range(h):
        row = ""
        for x in range(w):
            if not mask[y][x]:
                row += "."
            elif all(inside(x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                row += paint(x, y)
            else:
                row += "K"
        rows.append(row)
    return rows


def _post(height: int) -> Grid:
    """A bed post with a round knob on top."""
    knob = [".KKK.", "KibbK", "KbbgK", ".KKK."]
    return knob + _box(5, height, "b", shade="g", light="i")[1:]


# --- headboards (back layers) ---------------------------------------------------------------
def _planks() -> list[tuple[Grid, int, int]]:
    w, h = 34, 16
    rows = _box(w, h, "b", shade="g", light="i")
    board = []
    for y, r in enumerate(rows):
        cells = list(r)
        if 1 < y < h - 1:
            for x in range(6, w - 2, 6):
                cells[x] = "g"
        board.append("".join(cells))
    board[0] = ".." + board[0][2:-2] + ".."  # rounded top corners
    board[1] = ".K" + board[1][2:-2] + "K."
    post = _box(5, 34, "b", shade="g", light="i")
    return [(post, 2, 12), (post, 41, 12), (board, 7, 14)]


def _arch() -> list[tuple[Grid, int, int]]:
    """A tall headboard with an arched top and a carved line inside its edge, low posts."""
    w, h, rise, groove = 34, 21, 7, 3
    centre, radius = (w - 1) / 2, w / 2

    def top(x: int) -> int:
        return round(rise * (1 - math.sqrt(max(0.0, 1 - ((x - centre) / radius) ** 2))))

    def paint(x: int, y: int) -> str:
        if y == top(x) + 1:
            return "i"
        on_line = y == top(x) + groove and groove <= x <= w - 1 - groove
        if on_line or (x in (groove, w - 1 - groove) and y > top(x) + groove):
            return "g"
        return "g" if x == w - 2 else "b"

    mask = [[y >= top(x) for x in range(w)] for y in range(h)]
    post = _post(26)
    return [(post, 2, 17), (post, 41, 17), (_outlined(mask, paint), 7, 9)]


def _spindles() -> list[tuple[Grid, int, int]]:
    """Thin posts with a ball on top, a rail, and a row of spindles under it."""
    w = 34
    cells = ["."] * w
    for c in (4, 10, 23, 29):  # one-pixel spindles, mirrored about the middle
        cells[c - 1 : c + 2] = ["K", "b", "K"]
    cells[15:19] = ["K", "i", "b", "K"]  # a wider one in the middle
    bars = ["".join(cells)] * 10
    thin = [".KbK."] * 30
    ball = _post(1)[:4]
    return [
        (ball, 2, 10), (thin, 2, 14), (ball, 41, 10), (thin, 41, 14),
        (_box(w, 4, "b", shade="g", light="i"), 7, 13), (bars, 7, 17),
        (_box(w, 3, "b", shade="g"), 7, 27),
    ]  # fmt: skip


def _cozy() -> list[tuple[Grid, int, int]]:
    """An upholstered headboard with button tufts and rounded top corners."""
    w, h, r = 40, 22, 5

    def outside(x: int, y: int) -> bool:
        cx = r if x < r else w - 1 - r if x > w - 1 - r else x
        return y < r and (x - cx) ** 2 + (y - r) ** 2 > r**2

    def button(x: int, y: int) -> bool:
        return y in (5, 11, 17) and (x - 4) % 8 == (0 if y == 11 else 4)

    def paint(x: int, y: int) -> str:
        if button(x, y):
            return "g"
        if button(x + 1, y + 1) or y == 1:
            return "i"  # light on the top edge and on each puff, up and left of its button
        return "g" if x == w - 2 else "b"

    mask = [[not outside(x, y) for x in range(w)] for y in range(h)]
    return [(_outlined(mask, paint), 4, 9)]


def _castle() -> list[tuple[Grid, int, int]]:
    """A castle wall with battlements, a tower at each side and a flag on each tower."""

    def bricks(w: int, h: int, top: int) -> Grid:
        def paint(x: int, y: int) -> str:
            if y == top + 1:
                return "i"
            row = (y - top) // 3
            if (y - top) % 3 == 0 or (x + row * 3) % 6 == 0:
                return "g"  # mortar
            return "b"

        mask = [[y >= top and not (y < top + 2 and x % 4 == 3) for x in range(w)] for y in range(h)]
        return _outlined(mask, paint)

    flag = ["KXXX.", "KXXXX", "KXX..", "K....", "K...."]
    return [
        (bricks(34, 20, 0), 7, 11),
        (bricks(7, 40, 0), 1, 6), (bricks(7, 40, 0), 40, 6),
        (flag, 4, 1), (flag, 43, 1),
    ]  # fmt: skip


def _canopy() -> list[tuple[Grid, int, int]]:
    """A four-poster with a canopy and curtains tied back, in the quilt's fabric."""
    post = _box(4, 44, "b", shade="g", light="i")
    top = _box(46, 4, "b", shade="g", light="i")
    scallop = [x % 6 for x in range(42)]
    valance = [
        "K" + "u" * 40 + "K",
        "".join("K" if s in (0, 5) else "u" for s in scallop),
        "".join("K" if s in (1, 4) else "0" if s in (2, 3) else "." for s in scallop),
        "".join("K" if s in (2, 3) else "." for s in scallop),
    ]

    def curtain(left: bool) -> Grid:
        rows = []
        for y in range(24):
            w = 3 if 11 <= y < 15 else 6  # gathered where it is tied back
            fold = "u" * (w - 3) + "0"
            cells = "K" + (fold if left else fold[::-1]) + "K"
            rows.append(cells.ljust(7, ".") if left else cells.rjust(7, "."))
        tie = "KYYYK"
        rows[12] = tie.ljust(7, ".") if left else tie.rjust(7, ".")
        return rows

    panel = _box(34, 14, "b", shade="g", light="i")
    return [
        (panel, 7, 16), (post, 2, 4), (post, 42, 4), (top, 1, 2), (valance, 3, 6),
        (curtain(True), 5, 8), (curtain(False), 36, 8),
    ]  # fmt: skip


def _cloud() -> list[tuple[Grid, int, int]]:
    """A fluffy cloud in the pillow's colour, with a few little stars on it."""
    w, h = 42, 22
    bumps = [(6, 12, 6), (14, 7, 7), (21, 5, 7), (28, 7, 7), (36, 12, 6), (21, 14, 9)]
    mask = [
        [
            y >= 13 or any((x - cx) ** 2 + (y - cy) ** 2 <= r * r for cx, cy, r in bumps)
            for x in range(w)
        ]
        for y in range(h)
    ]
    stars = {(12, 9), (24, 8), (31, 12), (17, 14)}

    def paint(x: int, y: int) -> str:
        if (x, y) in stars:
            return "Y"
        if x == w - 2 or y == h - 2:
            return "k"
        return "Q"

    return [(_outlined(mask, paint), 3, 8)]


HEADBOARDS: dict[str, Callable[[], list[tuple[Grid, int, int]]]] = {
    "planks": _planks,
    "arch": _arch,
    "spindles": _spindles,
    "cozy": _cozy,
    "castle": _castle,
    "canopy": _canopy,
    "cloud": _cloud,
}
BED_STYLES = list(HEADBOARDS)  # the first is the default


# --- quilt patterns (front layers) ----------------------------------------------------------
# A pattern says which cells of the quilt's inside take the pattern colour. The inside is 39
# cells wide (its right column is in shade) and 6 rows tall below the shadow of the sheet's fold.
def _diamonds(x: int, y: int) -> bool:
    return (x + y * 2) % 8 == 0 or (x - y * 2) % 8 == 0


def _stripes(x: int, y: int) -> bool:
    return x % 7 in (3, 4)


def _checks(x: int, y: int) -> bool:
    return x % 8 in (0, 1) or y % 4 == 2


def _dots(x: int, y: int) -> bool:
    return y % 2 == 1 and (x + (y // 2 % 2) * 3) % 6 == 2


_STAR_AT = [(3, 1), (11, 3), (19, 1), (27, 3), (35, 1)]


def _stars(x: int, y: int) -> bool:
    return any(abs(x - sx) + abs(y - sy) <= 1 for sx, sy in _STAR_AT)


PATTERNS: dict[str, Callable[[int, int], bool] | None] = {
    "diamonds": _diamonds,
    "stripes": _stripes,
    "checks": _checks,
    "dots": _dots,
    "stars": _stars,
    "plain": None,
}
QUILT_PATTERNS = list(PATTERNS)  # the first is the default
# The layer name of each choice (none for a plain quilt or a style without one).
BED_LAYERS = {s: f"bed_{s}" for s in BED_STYLES}
QUILT_LAYERS = {p: f"quilt_{p}" for p, f in PATTERNS.items() if f is not None}


# --- decorations (any number, ADR-0021 note 2026-12-06) -----------------------------------------
# Each draws one bed frame from its place in the loop (``tick``, 0-7), so lights twinkle and the
# mobile sways. Lights, bunting and the mobile hang behind the character; the teddy sits in front.
_BULBS = ["Y", "X", "U", "V", "l"]


def _sag(x0: int, x1: int, y: int, depth: int) -> list[tuple[int, int]]:
    """Points of a string hanging between two nails, lowest in the middle."""
    span = x1 - x0
    return [(x, y + round(depth * math.sin(math.pi * (x - x0) / span))) for x in range(x0, x1 + 1)]


def _lights(cv: Canvas, tick: int) -> None:
    for i, (x, y) in enumerate(_sag(3, 44, 10, 4)):
        cv.stamp(["K"], x, y)
        if i % 5 == 2:
            n = i // 5
            lit = (n + tick) % 3 != 0
            colour = _BULBS[n % len(_BULBS)] if lit else "D"
            cv.stamp(["K", colour, colour], x, y)
            if lit:
                cv.stamp(["w"], x, y + 1)  # the glint of a lit bulb


def _bunting(cv: Canvas, tick: int) -> None:
    flags = ["X", "Y", "U", "V"]
    for i, (x, y) in enumerate(_sag(2, 45, 3, 3)):
        cv.stamp(["K"], x, y)
        if i % 6 == 1 and i < 42:
            c = flags[(i // 6) % len(flags)]
            if (i // 6 + tick) % 4 == 0:  # caught by a breeze
                cv.stamp([c * 4, c * 3 + ".", "." + c + ".."], x, y + 1)
            else:
                cv.stamp([c * 4, "." + c * 2 + ".", ".." + c + "."], x, y + 1)


def _mobile(cv: Canvas, tick: int) -> None:
    sway = [0, 1, 1, 1, 0, -1, -1, -1][tick % 8]
    cv.stamp(["K" * 15], 3, 0)
    cv.stamp(["K", "K"], 10, 1)  # where it hangs from
    moon = [".KYY", "KYK.", "KYK.", ".KYY"]
    star = [".Y.", "YwY", ".Y."]
    for x, length, art in ((4, 4, moon), (10, 7, star), (16, 3, star)):
        for y in range(1, length + 1):
            cv.stamp(["K"], x + 1 + (sway if y > length // 2 else 0), y)
        cv.stamp(art, x + sway, length + 1)


TEDDY: Grid = [
    ".KK...KK.",
    "K=+K.K+=K",
    ".K+++++K.",
    "K+++++++K",
    "K+K+++K+K",
    "K+++K+++K",
    ".K+xxx+K.",
    "..KKKKK..",
    ".K+++++K.",
    "K+=+++=+K",
    "K++=+=++K",
    ".KKKKKKK.",
]


def _teddy(cv: Canvas, tick: int) -> None:
    cv.stamp(TEDDY, 1, 21)


DECORATIONS: dict[str, Callable[[Canvas, int], None]] = {
    "lights": _lights,
    "bunting": _bunting,
    "mobile": _mobile,
    "teddy": _teddy,
}
BED_DECOR = list(DECORATIONS)
DECOR_BACK = ["lights", "bunting", "mobile"]  # behind the character; the rest in front


# --- night effects (one at a time) ----------------------------------------------------------
# Around the bed, never over the face: cells in FACE are skipped.
FACE = (12, 14, 36, 33)  # x0, y0, x1, y1 of the sleeping head


def _off_face(x: int, y: int) -> bool:
    x0, y0, x1, y1 = FACE
    return not (x0 <= x <= x1 and y0 <= y <= y1)


def _fireflies(cv: Canvas, tick: int) -> None:
    # Each firefly circles its own spot; they glow in turn.
    spots = [(4, 8), (43, 18), (7, 30), (40, 30), (24, 4), (2, 18)]
    loop = [(0, 0), (1, -1), (2, -1), (3, 0), (3, 1), (2, 2), (1, 2), (0, 1)]
    for n, (sx, sy) in enumerate(spots):
        dx, dy = loop[(tick + n * 3) % 8]
        x, y = sx + dx, sy + dy
        if not _off_face(x, y):
            continue
        if (tick + n) % 2:
            cv.stamp([".~.", "~Y~", ".~."], x - 1, y - 1)
        else:
            cv.stamp(["Y"], x, y)


def _stars(cv: Canvas, tick: int) -> None:
    # Little stars twinkle in and out around the bed.
    spots = [(3, 3), (14, 1), (29, 2), (45, 8), (2, 14), (44, 24), (8, 38), (38, 38), (20, 8)]
    for n, (x, y) in enumerate(spots):
        phase = (tick + n * 3) % 6
        if phase in (1, 3):
            cv.stamp(["w"], x, y)
        elif phase == 2:
            cv.stamp([".Y.", "YwY", ".Y."], x - 1, y - 1)


def _snow(cv: Canvas, tick: int) -> None:
    # Flakes drift down and a little sideways; one loop is 8 frames, 6 pixels a frame.
    for n in range(14):
        x0, y0 = (n * 13 + 3) % 47, (n * 17) % 48
        y = (y0 + tick * 6) % 48
        x = (x0 + (1 if (y // 8 + n) % 2 else 0)) % 48
        if _off_face(x, y) and y < FRAME_Y:
            cv.stamp(["w"] if n % 3 else [".w.", "wfw", ".w."], x - (0 if n % 3 else 1), y)


EFFECTS: dict[str, Callable[[Canvas, int], None] | None] = {
    "none": None,
    "fireflies": _fireflies,
    "stars": _stars,
    "snow": _snow,
}
BED_EFFECTS = list(EFFECTS)  # the first is the default
DECOR_LAYERS = {d: f"decor_{d}" for d in BED_DECOR}
EFFECT_LAYERS = {e: f"night_{e}" for e, f in EFFECTS.items() if f is not None}


def _quilt(w: int, h: int) -> Grid:
    """The quilt without a pattern: the sheet folded over the top, its shadow, a shaded side."""
    rows = [
        "K" * w,
        "K" + "x" * (w - 2) + "K",
        "K" + "x" * (w - 2) + "K",
        "K" + "K" * (w - 2) + "K",
        "K" + "0" * (w - 2) + "K",
    ]
    for _ in range(h - 6):
        rows.append("K" + "u" * (w - 3) + "0" + "K")
    rows.append("K" * w)
    return rows


PILLOW = _box(30, 8, "Q", shade="k")
PILLOW[-2] = "K" + "k" * 28 + "K"
QUILT = _quilt(42, 12)
FRAME = _box(44, 4, "b", shade="g", light="i")
BED_LEG = ["KK", "KK"]


def build_bed(p: Pose) -> Canvas:
    """The character asleep in bed: head on the pillow, tucked in up to the chin. The headboard
    and the quilt's pattern are layers (``layers``)."""
    cv = Canvas(SIZE, SIZE)
    cv.stamp(PILLOW, 9, 24)
    stamp_hair_back(cv, p)
    stamp_face(cv, p)
    cv.stamp(QUILT, QUILT_X, QUILT_Y - p.breathe)
    cv.stamp(FRAME, 2, FRAME_Y)
    cv.stamp(BED_LEG, 3, 46)
    cv.stamp(BED_LEG, 43, 46)
    for art, x, y in p.extras:
        cv.stamp(art, x, y)
    finish(cv)
    return cv


def layers(p: Pose) -> dict[str, Canvas]:
    """The bed's layers of one frame; empty when the character is not in bed."""
    names = [*BED_LAYERS.values(), *QUILT_LAYERS.values(), *DECOR_LAYERS.values(),
             *EFFECT_LAYERS.values()]  # fmt: skip
    out = {name: Canvas(SIZE, SIZE) for name in names}
    if not p.bed:
        return out
    for name, draw in DECORATIONS.items():
        draw(out[DECOR_LAYERS[name]], p.tick)
    for name, effect in EFFECTS.items():
        if effect is not None:
            effect(out[EFFECT_LAYERS[name]], p.tick)
            cut_in_front(out[EFFECT_LAYERS[name]], p)
    cut_in_front(out[DECOR_LAYERS["teddy"]], p)
    for style, make in HEADBOARDS.items():
        for art, x, y in make():
            out[BED_LAYERS[style]].stamp(art, x, y)
    top = QUILT_Y - p.breathe + 5  # the first row under the fold's shadow
    for name, pattern in PATTERNS.items():
        if pattern is None:
            continue
        cv = out[QUILT_LAYERS[name]]
        for y in range(FRAME_Y - top):
            row = "".join("v" if pattern(x, y) else "." for x in range(39))
            cv.stamp([row], QUILT_X + 1, top + y)
        cut_in_front(cv, p)
    return out
