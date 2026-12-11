"""The animations: the core states (ADR-0021), reactions to the user's own input, and the
sleep scene. ``STATES`` lists them in sheet order."""

from __future__ import annotations

from pixelart import Grid

from character.parts import (
    ACCENT,
    ALERT,
    BULB_OFF,
    BULB_ON,
    BULB_RAYS,
    EYE_R,
    EYE_Y,
    EYES,
    HEAD_X,
    HOURGLASS,
    METER,
    NOTEBOOK,
    PEN,
    RECOVER,
    SPARKLE_BIG,
    SPARKLE_SMALL,
    SWEAT,
    TABLET_ASK,
    TABLET_CHECK,
    WAVE_BIG,
    WAVE_SMALL,
    WRENCH_TILT,
    WRENCH_UP,
    Z_BIG,
    Z_SMALL,
)
from character.pose import Pose

# --- the 10 core states (ADR-0021) -------------------------------------------------------
# Each state: list of (Pose, duration in ms). Frame 0 is the still used in reduced-motion mode.

Frames = list[tuple[Pose, int]]


def idle() -> Frames:
    return [
        (Pose(), 400),
        (Pose(body_dy=1), 400),
        (Pose(body_dy=1), 400),
        (Pose(), 400),
        (Pose(eyes="blink"), 150),
        (Pose(), 400),
    ]


def listening() -> Frames:
    def f(waves: int, accent: bool, eyes: str = "wide", dy: int = 0) -> Pose:
        extras: list[tuple[Grid, int, int]] = []
        if waves >= 1:
            extras.append((WAVE_SMALL, 37, 12))
        if waves >= 2:
            extras.append((WAVE_BIG, 40, 10))
        if accent:
            extras.append((ACCENT, 38, 1))
        return Pose(eyes=eyes, mouth="o", head_dy=dy, extras=extras)

    return [
        (f(1, True), 200),
        (f(2, True), 200),
        (f(2, False, dy=1), 200),
        (f(0, False, dy=1), 200),
        (f(1, True, eyes="blink"), 120),
        (f(2, True), 200),
    ]


def thinking() -> Frames:
    def f(dots: int, eyes: str = "up", hand_dy: int = 0) -> Pose:
        extras: list[tuple[Grid, int, int]] = [(PEN, 22, 16 + hand_dy)]
        spots = [(["KK", "KK"], 36, 14), (["KKK", "KwK", "KKK"], 39, 10), (BULB_OFF, 42, 2)]
        extras += spots[:dots]
        return Pose(
            eyes=eyes,
            mouth="small",
            left="chin",
            left_dy=hand_dy,
            right="pocket",
            extras=extras,
        )

    return [
        (f(3), 300),
        (f(0), 300),
        (f(1), 300),
        (f(2), 300),
        (f(3, hand_dy=1), 300),
        (f(3, eyes="blink", hand_dy=1), 150),
    ]


def planning() -> Frames:
    lines = [  # notebook rows 3, 5, 7, 9 get a check box ticked, one per frame
        [],
        [(["V"], 1, 3)],
        [(["V"], 1, 3), (["V"], 1, 5)],
        [(["V"], 1, 3), (["V"], 1, 5), (["V"], 1, 7)],
    ]

    def f(step: int, pen_dx: int, bulb: bool) -> Pose:
        nx, ny = 26, 25
        extras: list[tuple[Grid, int, int]] = [(NOTEBOOK, nx, ny)]
        extras += [(art, nx + x, ny + y) for art, x, y in lines[step]]
        extras.append((["KSSSK", "KSSSK", ".KKK."], nx - 2 + pen_dx, ny + 7))
        extras.append((PEN, nx + 1 + pen_dx, ny + 3))
        extras.append((BULB_ON if bulb else BULB_OFF, 40, 2))
        if bulb:
            extras.append((BULB_RAYS, 37, 1))
        return Pose(
            eyes="open",
            mouth="smile",
            left="front",
            right="side",
            extras=extras,
        )

    return [
        (f(3, 0, True), 250),
        (f(0, 0, False), 250),
        (f(1, 2, False), 250),
        (f(1, 0, False), 250),
        (f(2, 2, False), 250),
        (f(3, 0, True), 400),
    ]


def tool_use() -> Frames:
    def f(tilt: bool, dy: int, spark: bool) -> Pose:
        wx, wy = (2, 6) if tilt else (4, 6 + dy)
        extras: list[tuple[Grid, int, int]] = [
            (WRENCH_TILT if tilt else WRENCH_UP, wx, wy),
            (METER, 29, 26),
        ]
        if spark:
            extras.append((SPARKLE_SMALL, 11, 4))
        return Pose(
            eyes="open",
            mouth="smile",
            left="raise",
            left_dy=dy,
            right="pocket",
            extras=extras,
        )

    return [
        (f(False, 0, False), 200),
        (f(True, 0, True), 200),
        (f(False, 1, False), 200),
        (f(True, 0, False), 200),
        (f(False, 0, True), 200),
        (f(False, 1, False), 200),
    ]


def waiting() -> Frames:
    def f(glass: str, eyes: str, tap: bool) -> Pose:
        return Pose(eyes=eyes, mouth="flat", tap=tap, extras=[(HOURGLASS[glass], 39, 4)])

    return [
        (f("top", "open", False), 300),
        (f("top", "side", True), 300),
        (f("mid", "side", False), 300),
        (f("mid", "open", True), 300),
        (f("bottom", "open", False), 300),
        (f("bottom", "blink", True), 150),
    ]


def requesting_approval() -> Frames:
    def f(up: int, accent: bool) -> Pose:
        extras: list[tuple[Grid, int, int]] = [(TABLET_ASK, 35, 25)]
        extras.append((["KSSK", "KSSK", ".KK."], 34, 30))
        if accent:
            extras.append((ACCENT, 38, 2))
        return Pose(
            eyes="open",
            mouth="smile",
            left="raise",
            left_dy=up,
            right="side",
            extras=extras,
        )

    return [
        (f(0, True), 300),
        (f(-1, True), 300),
        (f(0, False), 300),
        (f(-1, False), 300),
    ]


def error_recovery() -> Frames:
    def scratch(dy: int) -> Pose:
        return Pose(
            eyes="squint",
            mouth="frown",
            left="raise",
            left_dx=4,
            left_dy=dy - 3,
            extras=[(SWEAT, 37, 11)],
        )

    return [
        (Pose(eyes="wide", mouth="o", extras=[(ALERT, 38, 4)]), 300),
        (Pose(eyes="wide", mouth="o", head_dy=1, extras=[(ALERT, 38, 5)]), 200),
        (scratch(0), 250),
        (scratch(1), 250),
        (scratch(0), 250),
        (Pose(eyes="blink", mouth="flat"), 150),
        (Pose(eyes="open", mouth="smile", extras=[(RECOVER, 38, 5)]), 300),
        (Pose(eyes="happy", mouth="smile"), 400),
    ]


def success() -> Frames:
    def f(up: int, sparkle: int, mouth: str = "open") -> Pose:
        spots = [(SPARKLE_BIG, 39, 3), (SPARKLE_SMALL, 2, 4), (SPARKLE_SMALL, 43, 12)]
        extras: list[tuple[Grid, int, int]] = [(TABLET_CHECK, 35, 25)]
        extras.append((["KSSK", "KSSK", ".KK."], 34, 30))
        extras += spots[:sparkle]
        return Pose(
            eyes="happy",
            mouth=mouth,
            left="raise",
            left_dy=up,
            right="side",
            extras=extras,
        )

    return [
        (f(0, 3), 250),
        (f(-2, 1), 150),
        (f(0, 2), 150),
        (f(-2, 3), 150),
        (f(0, 1), 250),
        (f(0, 2, mouth="smile"), 400),
    ]


def sleeping() -> Frames:
    def f(dy: int, zs: list[tuple[Grid, int, int]]) -> Pose:
        return Pose(eyes="sleep", mouth="small", head_dy=1, body_dy=dy, extras=zs)

    return [
        (f(0, [(Z_SMALL, 37, 12), (Z_BIG, 40, 6)]), 600),
        (f(1, [(Z_SMALL, 37, 12)]), 600),
        (f(1, [(Z_SMALL, 37, 11), (Z_BIG, 40, 5)]), 600),
        (f(0, [(Z_BIG, 40, 4)]), 600),
    ]


HEART: Grid = [".rr.rr.", "rlrrrrr", "rlrrrrr", ".rrrrr.", "..rrr..", "...r..."]
HEART_SMALL: Grid = ["r.r", "rrr", ".r."]


# --- reactions to the user's own mouse input (not agent states; ADR-0021 stays honest) ----
# poked, giggle (a click), petted (a few quick clicks), dizzy (a flurry), wave (the cursor
# comes back after a while), held / land (dragged and dropped), yawn (woken from sleep).
def poked() -> Frames:
    return [
        (Pose(eyes="wide", mouth="o", body_dy=1, extras=[(ACCENT, 38, 2)]), 90),
        (Pose(eyes="wide", mouth="open", head_dy=-1), 140),
        (Pose(eyes="happy", mouth="open"), 180),
        (Pose(eyes="happy", mouth="smile"), 320),
    ]


def petted() -> Frames:
    def f(dy: int, hearts: list[tuple[Grid, int, int]]) -> Pose:
        return Pose(eyes="happy", mouth="smile", head_dy=dy, extras=hearts)

    return [
        (f(0, [(HEART_SMALL, 38, 10)]), 220),
        (f(1, [(HEART, 37, 4)]), 220),
        (f(0, [(HEART, 38, 2), (HEART_SMALL, 33, 9)]), 220),
        (f(1, [(HEART_SMALL, 39, 1)]), 260),
    ]


NOTE: Grid = ["..YY", "..Yy", "..Y.", "YYY.", "YYY."]
STAR: Grid = [".Y.", "YwY", ".Y."]
DROP: Grid = [".T.", "TTT", ".T."]


def giggle() -> Frames:
    def f(eyes: str, mouth: str, dy: int, nx: int, ny: int) -> Pose:
        return Pose(eyes=eyes, mouth=mouth, body_dy=dy, extras=[(NOTE, nx, ny)])

    return [
        (f("squint", "open", 0, 38, 10), 120),
        (f("happy", "open", 1, 39, 8), 120),
        (f("squint", "open", 0, 40, 6), 120),
        (f("happy", "open", 1, 41, 4), 120),
        (f("happy", "smile", 0, 42, 2), 260),
    ]


def wave() -> Frames:
    def f(dx: int, mouth: str = "open") -> Pose:
        return Pose(eyes="happy", mouth=mouth, left="raise", left_dx=dx)

    return [(f(0), 140), (f(-2), 140), (f(0), 140), (f(-2), 140), (f(0, "smile"), 300)]


def dizzy() -> Frames:
    # Stars circle the head after a flurry of clicks.
    ring = [(12, 0), (21, -1), (30, 0), (36, 3), (30, 5), (21, 6), (12, 5), (7, 3)]

    def f(i: int, dy: int) -> Pose:
        stars = [(STAR, *ring[(i + k * 3) % len(ring)]) for k in range(3)]
        stars = [(g, x, max(0, y)) for g, x, y in stars]
        return Pose(eyes="dizzy", mouth="wavy", head_dy=dy, extras=stars)

    return [(f(i, i % 2), 110) for i in range(7)] + [(f(7, 0), 300)]


def held() -> Frames:
    # Picked up and carried while the user drags the window: arms flail in turn, feet kick,
    # little swooshes on the sides. Loops for as long as the mouse button is held.
    swoosh_l: Grid = ["e.", ".e", "e."]
    swoosh_r: Grid = [".e", "e.", ".e"]

    def f(
        lift: int, eyes: str, mouth: str, kick: str, dy: int, extra: list[tuple[Grid, int, int]]
    ) -> Pose:
        return Pose(
            eyes=eyes, mouth=mouth, left="raise", right="raise",
            left_dy=-lift, right_dy=lift - 1, body_dy=dy,
            tap=kick == "right", tap_left=kick == "left", extras=extra,
        )  # fmt: skip

    return [
        (f(0, "wide", "o", "right", 0, [(swoosh_l, 2, 28)]), 110),
        (f(1, "wide", "open", "left", 1, [(swoosh_r, 44, 28)]), 110),
        (f(0, "happy", "open", "right", 0, [(swoosh_l, 1, 26)]), 110),
        (f(1, "wide", "o", "left", 1, [(swoosh_r, 45, 26), (DROP, 38, 9)]), 110),
        (f(0, "wide", "open", "right", 0, [(swoosh_l, 2, 28), (DROP, 39, 11)]), 110),
        (f(1, "happy", "open", "left", 1, [(swoosh_r, 44, 28)]), 110),
        (f(0, "blink", "o", "right", 0, []), 90),
        (f(1, "wide", "o", "left", 1, [(swoosh_l, 1, 26), (swoosh_r, 45, 26)]), 110),
    ]


def land() -> Frames:
    return [
        (Pose(eyes="blink", mouth="flat", body_dy=2, head_dy=1), 90),
        (Pose(eyes="wide", mouth="o", body_dy=1), 110),
        (Pose(eyes="happy", mouth="smile"), 260),
    ]


def yawn() -> Frames:
    # Waking up from sleep: a stretch and a yawn.
    return [
        (Pose(eyes="sleep", mouth="small", head_dy=1), 200),
        (Pose(eyes="sleep", mouth="o", left="raise", right="raise"), 260),
        (Pose(eyes="squint", mouth="open", left="raise", right="raise", left_dy=-1), 320),
        (Pose(eyes="blink", mouth="small"), 120),
        (Pose(eyes="open", mouth="smile"), 260),
    ]


# Added 2026-12-06: more answers to a click or a drag, picked at random by the companion.
def surprised() -> Frames:
    def f(eyes: str, mouth: str, dy: int, accent: int | None) -> Pose:
        extras = [] if accent is None else [(ACCENT, 38, accent)]
        return Pose(eyes=eyes, mouth=mouth, head_dy=dy, left="raise", right="raise",
                    left_dy=dy, right_dy=dy - 1, extras=extras)  # fmt: skip

    return [
        (f("wide", "o", -1, 2), 110),
        (f("wide", "open", -1, 0), 170),
        (f("wide", "o", 0, None), 160),
        (Pose(eyes="blink", mouth="small"), 90),
        (Pose(eyes="open", mouth="smile"), 260),
    ]


def laugh() -> Frames:
    # A belly laugh: shaking, eyes shut tight, a tear of joy on each side in turn.
    def f(eyes: str, dy: int, drop: tuple[int, int] | None) -> Pose:
        extras = [] if drop is None else [(DROP, *drop)]
        return Pose(eyes=eyes, mouth="grin", body_dy=dy, head_dy=dy, extras=extras)

    return [
        (f("squint", 0, None), 110),
        (f("happy", 1, (7, 12)), 110),
        (f("squint", 0, (6, 14)), 110),
        (f("happy", 1, (38, 12)), 110),
        (f("squint", 0, (39, 14)), 110),
        (f("happy", 1, None), 110),
        (Pose(eyes="happy", mouth="smile"), 280),
    ]


def love() -> Frames:
    # Heart eyes, and hearts floating up and away.
    def f(dy: int, hearts: list[tuple[Grid, int, int]], eyes: str = "heart") -> Pose:
        return Pose(eyes=eyes, mouth="smile", head_dy=dy, left="front", extras=hearts)

    return [
        (f(0, [(HEART_SMALL, 37, 12)]), 180),
        (f(1, [(HEART_SMALL, 38, 9), (HEART_SMALL, 6, 13)]), 180),
        (f(0, [(HEART, 37, 5), (HEART_SMALL, 5, 10)]), 180),
        (f(1, [(HEART, 38, 2), (HEART, 3, 5)]), 180),
        (f(0, [(HEART_SMALL, 40, 0), (HEART, 2, 2)]), 180),
        (f(0, [(HEART_SMALL, 3, 0)], "happy"), 300),
    ]


def cheer() -> Frames:
    # Both arms up in turn, a hop, and sparkles.
    def f(lift: int, dy: int, sparks: list[tuple[Grid, int, int]], mouth: str = "open") -> Pose:
        return Pose(
            eyes="happy", mouth=mouth, left="raise", right="raise",
            left_dy=-lift, right_dy=lift - 1, body_dy=dy, tap=lift == 1, tap_left=lift == 0,
            extras=sparks,
        )  # fmt: skip

    return [
        (f(0, 1, [(SPARKLE_SMALL, 4, 8)]), 130),
        (f(1, 0, [(SPARKLE_BIG, 39, 4)]), 130),
        (f(0, 1, [(SPARKLE_SMALL, 40, 10), (SPARKLE_BIG, 2, 3)]), 130),
        (f(1, 0, [(SPARKLE_BIG, 40, 2)]), 130),
        (f(0, 1, [(SPARKLE_SMALL, 3, 6)]), 130),
        (f(1, 0, [], "smile"), 260),
    ]


def carried() -> Frames:
    # The happy way to be dragged: arms up like on a ride, feet swinging, music notes.
    def f(lift: int, dy: int, note: tuple[int, int] | None, eyes: str = "happy") -> Pose:
        extras = [] if note is None else [(NOTE, *note)]
        return Pose(
            eyes=eyes, mouth="grin" if lift else "open", left="raise", right="raise",
            left_dy=-1, right_dy=-1, body_dy=dy, tap=lift == 1, tap_left=lift == 0,
            extras=extras,
        )  # fmt: skip

    return [
        (f(0, 0, (39, 10)), 130),
        (f(1, 1, (40, 8)), 130),
        (f(0, 0, (41, 6)), 130),
        (f(1, 1, (42, 4)), 130),
        (f(0, 0, (4, 10)), 130),
        (f(1, 1, (3, 8), "squint"), 130),
        (f(0, 0, (2, 6)), 130),
        (f(1, 1, None), 130),
    ]


# Added 2026-12-07: richer click, drag, and landing variety (ADR-0021: user-triggered only).
def dance() -> Frames:
    # Bouncy groove: alternating raised hands, foot taps, and floating music notes.
    def f(side: int, dy: int, note: tuple[int, int] | None, eyes: str = "happy") -> Pose:
        extras = [] if note is None else [(NOTE, *note)]
        return Pose(
            eyes=eyes,
            mouth="grin" if dy == 0 else "smile",
            left="raise" if side == 0 else "side",
            right="side" if side == 0 else "raise",
            left_dy=-1 if side == 0 else 0,
            right_dy=-1 if side == 1 else 0,
            body_dy=dy,
            tap=side == 0,
            tap_left=side == 1,
            extras=extras,
        )

    return [
        (f(0, 0, (39, 9)), 140),
        (f(0, 1, (40, 6)), 140),
        (f(1, 0, (4, 9), "squint"), 140),
        (f(1, 1, (3, 6)), 140),
        (f(0, 0, (38, 7), "star"), 140),
        (f(0, 1, (40, 4)), 140),
        (f(1, 0, (5, 7)), 140),
        (f(1, 1, None, "happy"), 220),
    ]


def shy() -> Frames:
    # Bashful reaction: hand near cheek, glancing away, tiny hearts & sparkles.
    return [
        (
            Pose(
                eyes="blink", mouth="small", head_dy=1, left="chin", extras=[(HEART_SMALL, 37, 11)]
            ),
            170,
        ),
        (
            Pose(eyes="up", mouth="smile", head_dy=1, left="chin", extras=[(HEART_SMALL, 38, 8)]),
            220,
        ),
        (
            Pose(
                eyes="happy",
                mouth="small",
                left="chin",
                extras=[(SPARKLE_SMALL, 5, 10), (HEART_SMALL, 39, 5)],
            ),
            220,
        ),
        (
            Pose(
                eyes="blink", mouth="smile", head_dy=1, left="chin", extras=[(SPARKLE_SMALL, 4, 7)]
            ),
            160,
        ),
        (Pose(eyes="happy", mouth="smile", left="front", extras=[]), 260),
    ]


def proud() -> Frames:
    # Beaming star-eyed pose with golden sparkles bursting on both sides.
    return [
        (
            Pose(
                eyes="star",
                mouth="grin",
                left="front",
                right="side",
                extras=[(SPARKLE_SMALL, 5, 8)],
            ),
            160,
        ),
        (
            Pose(
                eyes="star",
                mouth="grin",
                left="raise",
                right="raise",
                left_dy=-1,
                right_dy=-1,
                extras=[(SPARKLE_BIG, 39, 4), (SPARKLE_SMALL, 4, 10)],
            ),
            220,
        ),
        (
            Pose(
                eyes="happy",
                mouth="open",
                left="raise",
                right="raise",
                body_dy=1,
                extras=[(SPARKLE_BIG, 2, 4), (SPARKLE_SMALL, 40, 9)],
            ),
            200,
        ),
        (
            Pose(
                eyes="star",
                mouth="grin",
                left="front",
                right="front",
                extras=[(SPARKLE_BIG, 39, 3)],
            ),
            240,
        ),
        (Pose(eyes="happy", mouth="smile"), 260),
    ]


def zoom() -> Frames:
    # Heroic flying drag animation: star/wide eyes, raised arms, rushing wind swooshes.
    wind_l = [".TT", "TT.", ".TT"]
    wind_r = ["TT.", ".TT", "TT."]

    def f(i: int, eyes: str, mouth: str, dy: int) -> Pose:
        extras: list[tuple[Grid, int, int]] = [
            (wind_l, 1, 20 + (i % 3) * 3),
            (wind_r, 44, 22 + ((i + 1) % 3) * 3),
        ]
        if i % 2 == 0:
            extras.append((SPARKLE_SMALL, 39 if i % 4 == 0 else 4, 5))
        return Pose(
            eyes=eyes,
            mouth=mouth,
            left="raise",
            right="raise",
            left_dy=-1,
            right_dy=-1,
            body_dy=dy,
            tap=i % 2 == 0,
            tap_left=i % 2 == 1,
            extras=extras,
        )

    return [
        (f(0, "star", "grin", 0), 110),
        (f(1, "wide", "open", 1), 110),
        (f(2, "star", "grin", 0), 110),
        (f(3, "happy", "open", 1), 110),
        (f(4, "star", "grin", 0), 110),
        (f(5, "wide", "open", 1), 110),
        (f(6, "star", "grin", 0), 110),
        (f(7, "happy", "smile", 1), 110),
    ]


def flop() -> Frames:
    # Comedic bouncy landing with quick wobble and proud recovery.
    return [
        (Pose(eyes="squint", mouth="o", body_dy=2, head_dy=2, left="side", right="side"), 100),
        (
            Pose(eyes="dizzy", mouth="flat", body_dy=2, head_dy=1, extras=[(SPARKLE_SMALL, 39, 8)]),
            130,
        ),
        (Pose(eyes="wide", mouth="o", body_dy=0, left="raise", right="raise"), 110),
        (Pose(eyes="happy", mouth="grin", extras=[(SPARKLE_BIG, 39, 5)]), 220),
        (Pose(eyes="happy", mouth="smile"), 240),
    ]


# The sleep scene: Z's drift up from the pillow in turn, the quilt rises and falls slowly, and
# now and then a little snore bubble grows and pops (2026-12-06).
_Z_PATH = [(33, 12), (34, 10), (35, 8), (36, 6), (38, 5), (39, 3), (40, 2), (42, 0)]
BUBBLES: list[Grid] = [
    [".T.", "TwT", ".T."],
    [".TT.", "Tw.T", "T..T", ".TT."],
    [".TTT.", "Tw..T", "T...T", "T...T", ".TTT."],
    ["T...T", ".....", "..T..", ".....", "T...T"],  # pop
]


def bed() -> Frames:
    breathe = [0, 0, 1, 1, 1, 1, 0, 0]

    def f(i: int) -> Pose:
        zs: list[tuple[Grid, int, int]] = []
        for k in (i, (i + 4) % 8):
            x, y = _Z_PATH[k]
            zs.append((Z_SMALL if k < 4 else Z_BIG, x, y))
        bubble = {3: 0, 4: 1, 5: 2, 6: 3}.get(i)
        if bubble is not None:
            art = BUBBLES[bubble]
            zs.append((art, 30 - len(art[0]) // 2, 30 - len(art) // 2))  # beside the mouth
        mouth = "o" if bubble in (1, 2) else "small"
        return Pose(bed=True, eyes="sleep", mouth=mouth, breathe=breathe[i], extras=zs, tick=i)

    return [(f(i), 450) for i in range(8)]


def walk() -> Frames:
    """A bouncy walk to and from the bed: feet step in turn, arms swing, the body bobs."""

    def f(phase: int, eyes: str = "open") -> Pose:
        left_swing = phase in (0, 1)
        return Pose(
            eyes=eyes, mouth="smile",
            left="side" if left_swing else "pocket", right="pocket" if left_swing else "side",
            left_dy=-1 if phase == 1 else 0, right_dy=-1 if phase == 3 else 0,
            body_dy=1 if phase in (0, 2) else 0, tap=phase == 1, tap_left=phase == 3,
        )  # fmt: skip

    return [(f(i % 4, "blink" if i == 6 else "open"), 120) for i in range(8)]


# --- additional honest event-driven states (ADR-0021, ADR-0054, proactive/summon) --------

QUESTION: Grid = [
    ".KKKK.",
    "KYYYYK",
    "KYKKYK",
    ".KKYYK",
    "..KYK.",
    "..KKK.",
    "..KYK.",
    "..KKK.",
]

GEAR_A: Grid = [
    "..KKK..",
    ".KEEEK.",
    "KEKYKEK",
    "KEYwYEK",
    "KEKYKEK",
    ".KEeEK.",
    "..KKK..",
]
GEAR_B: Grid = [
    "KK...KK",
    "KEKKKEK",
    ".KEYEK.",
    ".KYwYK.",
    ".KEYEK.",
    "KEKKKeK",
    "KK...KK",
]
GEAR_SMALL_A: Grid = [
    ".KKK.",
    "KEEEK",
    "KEYEK",
    "KEeEK",
    ".KKK.",
]
GEAR_SMALL_B: Grid = [
    "K.K.K",
    ".KEK.",
    "KEYEK",
    ".KeK.",
    "K.K.K",
]

ENVELOPE: Grid = [
    "KKKKKKKKK",
    "KFFFFFFFK",
    "KFKFFFKFK",
    "KFFKFKFFK",
    "KFFFrFFFK",
    "KFFfffFFK",
    "KKKKKKKKK",
]
NOTICE_EXCLAM: Grid = [
    "KKKK",
    "KYYK",
    "KYYK",
    "KYYK",
    "KYYK",
    "KKKK",
    "KYYK",
    "KKKK",
]


def unsure() -> Frames:
    """Gentle shrug, flat mouth, and pixel '?' above the head (ADR-0054 doubted outcome)."""

    def f(eyes: str, dy: int, qy: int) -> Pose:
        return Pose(
            eyes=eyes,
            mouth="flat",
            left="side",
            right="side",
            left_dy=-1 - dy,
            right_dy=-1 - dy,
            head_dy=dy,
            extras=[(QUESTION, 39, qy)],
        )

    return [
        (f("side", 0, 2), 340),
        (f("side", 1, 1), 340),
        (f("open", 1, 1), 340),
        (f("open", 0, 2), 340),
        (f("blink", 0, 2), 150),
        (f("side", 0, 2), 340),
    ]


def warming() -> Frames:
    """Stretching and rubbing eyes with subtle pixel gears while llama-server wakes."""

    def f(
        eyes: str,
        mouth: str,
        left: str,
        right: str,
        left_dy: int,
        right_dy: int,
        phase: int,
        head_dy: int = 0,
    ) -> Pose:
        extras: list[tuple[Grid, int, int]] = [
            (GEAR_A if phase == 0 else GEAR_B, 39, 4),
            (GEAR_SMALL_B if phase == 0 else GEAR_SMALL_A, 3, 5),
        ]
        return Pose(
            eyes=eyes,
            mouth=mouth,
            left=left,
            right=right,
            left_dy=left_dy,
            right_dy=right_dy,
            head_dy=head_dy,
            extras=extras,
        )

    return [
        (f("squint", "small", "chin", "raise", -2, -1, 0, 1), 280),
        (f("sleep", "o", "raise", "raise", -1, -1, 1, 0), 300),
        (f("squint", "o", "raise", "raise", -1, -1, 0, 0), 280),
        (f("blink", "small", "chin", "side", -1, 0, 1, 1), 160),
        (f("open", "smile", "side", "side", 0, 0, 0, 0), 280),
        (f("open", "smile", "pocket", "pocket", 0, 0, 1, 0), 280),
    ]


def notice() -> Frames:
    """Perks up holding a pixel envelope with a golden '!' when a proactive notice arrives."""

    def f(eyes: str, mouth: str, lift: int, mark_y: int, head_dy: int = 0) -> Pose:
        extras: list[tuple[Grid, int, int]] = [
            (ENVELOPE, 34, 24 - lift),
            (["KSSK", "KSSK", ".KK."], 33, 29 - lift),
            (NOTICE_EXCLAM, 40, mark_y),
        ]
        return Pose(
            eyes=eyes,
            mouth=mouth,
            left="raise",
            left_dy=-lift,
            right="side",
            head_dy=head_dy,
            extras=extras,
        )

    return [
        (f("wide", "o", 1, 2, -1), 240),
        (f("wide", "smile", 1, 1, 0), 260),
        (f("open", "smile", 0, 2, 0), 260),
        (f("happy", "smile", 1, 1, 0), 280),
        (f("blink", "smile", 0, 2, 0), 140),
        (f("open", "smile", 0, 2, 0), 280),
    ]


def bed_notice() -> Frames:
    """Stays in bed with one eye peeking open and '!' replacing Z (no wake-up walk)."""
    breathe = [0, 0, 1, 1, 0, 0]

    def f(i: int, open_eye: str, mark_y: int) -> Pose:
        extras: list[tuple[Grid, int, int]] = [
            (EYES[open_eye], HEAD_X + EYE_R, 12 + EYE_Y),
            (NOTICE_EXCLAM, 39, mark_y),
        ]
        return Pose(
            bed=True,
            eyes="sleep",
            mouth="o" if i in (0, 1) else "small",
            breathe=breathe[i],
            extras=extras,
            tick=i,
        )

    return [
        (f(0, "wide", 4), 380),
        (f(1, "open", 3), 380),
        (f(2, "open", 4), 380),
        (f(3, "wide", 3), 380),
        (f(4, "blink", 4), 150),
        (f(5, "open", 4), 380),
    ]


def summoned() -> Frames:
    """Quick alert pop-in pose transitioning cleanly into listening."""
    return [
        (
            Pose(
                eyes="wide",
                mouth="o",
                head_dy=-1,
                left="raise",
                right="side",
                left_dy=-1,
                extras=[(ACCENT, 38, 1), (SPARKLE_SMALL, 4, 5)],
            ),
            90,
        ),
        (
            Pose(
                eyes="wide",
                mouth="o",
                body_dy=1,
                left="front",
                right="side",
                extras=[(ACCENT, 38, 2), (WAVE_SMALL, 37, 12)],
            ),
            110,
        ),
        (
            Pose(
                eyes="wide",
                mouth="o",
                extras=[(WAVE_SMALL, 37, 12), (WAVE_BIG, 40, 10), (ACCENT, 38, 1)],
            ),
            130,
        ),
        (
            Pose(
                eyes="wide",
                mouth="o",
                extras=[(WAVE_SMALL, 37, 12), (ACCENT, 38, 1)],
            ),
            180,
        ),
    ]


STATES = {
    "idle": idle,
    "listening": listening,
    "thinking": thinking,
    "planning": planning,
    "tool_use": tool_use,
    "waiting": waiting,
    "requesting_approval": requesting_approval,
    "error_recovery": error_recovery,
    "success": success,
    "sleeping": sleeping,
    "poked": poked,
    "petted": petted,
    "giggle": giggle,
    "wave": wave,
    "dizzy": dizzy,
    "held": held,
    "land": land,
    "yawn": yawn,
    "surprised": surprised,
    "laugh": laugh,
    "love": love,
    "cheer": cheer,
    "carried": carried,
    "dance": dance,
    "shy": shy,
    "proud": proud,
    "zoom": zoom,
    "flop": flop,
    "walk": walk,
    "bed": bed,
    "unsure": unsure,
    "warming": warming,
    "notice": notice,
    "bed_notice": bed_notice,
    "summoned": summoned,
}
