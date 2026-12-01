"""SPA companion character: palette, body parts, outfits and the 10 core state animations.

Original art for SPA (ADR-0021, ADR-0023). Frames are 48x48 and built by layering parts:
legs, torso, head, face, arms, props, effects. Outfits recolor the same torso and sleeves.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pixelart import RGB, Canvas, Grid

SIZE = 48

PALETTE: dict[str, RGB] = {
    "K": (43, 29, 28),  # outline, eyes
    "H": (139, 74, 43),  # hair
    "h": (95, 48, 29),  # hair shadow
    "L": (184, 112, 63),  # hair highlight
    "S": (246, 207, 168),  # skin
    "s": (224, 169, 131),  # skin shadow
    "B": (240, 154, 138),  # blush
    "w": (255, 255, 255),  # white
    "M": (140, 59, 48),  # mouth inside
    "C": (241, 232, 214),  # hoodie cream
    "c": (211, 198, 174),  # hoodie shadow
    "D": (61, 58, 74),  # drawstrings, dark details
    "R": (91, 97, 119),  # robot logo
    "P": (52, 49, 63),  # cargo pants
    "p": (36, 34, 45),  # pants shadow
    "W": (245, 243, 238),  # sneakers
    "G": (154, 151, 163),  # sneaker grey
    "Y": (245, 197, 66),  # accent yellow
    "y": (211, 154, 42),  # accent shadow
    "T": (159, 216, 224),  # glass, water
    "t": (95, 168, 184),  # glass shadow
    "E": (184, 188, 200),  # metal
    "e": (124, 128, 144),  # metal shadow
    "N": (44, 53, 80),  # screen dark
    "V": (108, 192, 112),  # check green
    "X": (224, 96, 90),  # error red
    "F": (251, 248, 240),  # paper
    "f": (201, 194, 180),  # paper lines
    "U": (106, 168, 232),  # screen blue
    "I": (185, 180, 232),  # sleep letters
}

# Outfit keys: J jacket panel, j panel shadow, d drawstring or trim, z hoodie or trim,
# A sleeve, a sleeve shadow, Q cuff.
OUTFITS: dict[str, dict[str, RGB]] = {
    "hoodie": {
        "J": PALETTE["C"],
        "j": PALETTE["c"],
        "d": PALETTE["D"],
        "z": PALETTE["C"],
        "A": PALETTE["C"],
        "a": PALETTE["c"],
        "Q": PALETTE["c"],
    },
    "cardigan": {
        "J": (216, 185, 140),
        "j": (178, 146, 104),
        "d": (178, 146, 104),
        "z": (178, 146, 104),
        "A": (216, 185, 140),
        "a": (178, 146, 104),
        "Q": PALETTE["D"],
    },
    "vest": {
        "J": (64, 66, 78),
        "j": (44, 46, 56),
        "d": PALETTE["Y"],
        "z": PALETTE["Y"],
        "A": PALETTE["C"],
        "a": PALETTE["c"],
        "Q": PALETTE["c"],
    },
    "gold": {
        "J": (250, 248, 243),
        "j": (222, 215, 200),
        "d": (224, 178, 60),
        "z": (224, 178, 60),
        "A": (250, 248, 243),
        "a": (222, 215, 200),
        "Q": (224, 178, 60),
    },
}

# --- body parts --------------------------------------------------------------------------

HEAD: Grid = [  # 28 wide, placed at x=10
    "..............KK............",
    ".............KLHK...........",
    "............KHHK............",
    "......KK..KKKHHKKK..KK......",
    "......KHKHHHHHHHHHHKHK......",
    ".....KHHHLLHHHHHHLLHHHK.....",
    "....KHHhHHHHHHHHHHHHhHHK....",
    "...KHHHHHhHHHHHHhHHHHHHHK...",
    "...KHHHhHHHHHhHHHHHHhHHHK...",
    ".KHHHHhHHSHHHHHHhSHHHHhHHHK.",
    "..KHHhSSSSHSSSSSSHSSSShHHK..",
    "..KHHhSSSSSSSSSSSSSSSShHHK..",
    "..KHHhSSSKKKSSSSKKKSSShHHK..",
    "..KHHhSSSwKKSSSSwKKSSShHHK..",
    "..KHHhSSSKKKSSSSKKKSSShHHK..",
    "..KHHhSSSKKKSSSSKKKSSShHHK..",
    "...KhSSBBBSSSSSSSSBBBSShK...",
    "...KhSSSSSSSKSSKSSSSSSShK...",
    "....KsSSSSSSSKKSSSSSSSsK....",
    ".....KsSSSSSSSSSSSSSSsK.....",
    ".......KssSSSSSSSSssK.......",
    "........KKKKKKKKKKKK........",
]
HEAD_X, HEAD_Y = 10, 1
EYE_L, EYE_R, EYE_Y = 9, 16, 12  # head-local eye boxes are 3x4
MOUTH_X, MOUTH_Y = 11, 17  # head-local mouth box is 6x3

TORSO: Grid = [  # 24 wide, placed at x=12, y=22
    "....KCCK........KCCK....",
    "...KCCCcKssssssKcCCCK...",
    "..KjJJJdKssssssKdJJJjK..",
    "..KjJJJdCcKKKKcCdJJJjK..",
    "..KjJJJdCCCCCCCCdJJJjK..",
    "..KjJJJdCCCRRCCCdJJJjK..",
    "..KjJJJdCRRRRRRCdJJJjK..",
    "..KjJJJzCRCRRCRCzJJJjK..",
    "..KjJJJzCRRRRRRCzJJJjK..",
    "..KjJJJzCCCCCCCCzJJJjK..",
    "..KjJJJzCKKKKKKCzJJJjK..",
    "..KjjJJzcKccccKczJJjjK..",
    "..KjjjJzccccccccJjjjK...",
    "..KKKKKKKKKKKKKKKKKKKK..",
]
TORSO_X, TORSO_Y = 12, 22

LEGS: Grid = [  # 24 wide, placed at x=12, y=36
    "...KPPPPPPPPPPPPPPPPK...",
    "...KPPpPPPPPPPPPPpPPK...",
    "...KPPpPPPPKKPPPPpPPK...",
    "...KPpPPPPK..KPPPPpPK...",
    "...KpKKKPPK..KPPKKKpK...",
    "...KpPPpPPK..KPPpPPpK...",
    "...KpPPpPPK..KPPpPPpK...",
    "...KPPPPPPK..KPPPPPPK...",
    "...KKKKKKKK..KKKKKKKK...",
    "..KWWWWGWWK..KWWGWWWWK..",
    "..KGGWWWWWK..KWWWWWGGK..",
    "..KKKKKKKKK..KKKKKKKKK..",
]
LEGS_X, LEGS_Y = 12, 36

# Arms are drawn for the left side of the screen; flip=True puts them on the right.
ARMS: dict[str, tuple[int, int, Grid]] = {
    # hand tucked into the hoodie pocket
    "pocket": (
        10,
        24,
        [
            "...KK",
            "..KAAK",
            ".KAAAK",
            ".KAAaK",
            "KAAAaK",
            "KAAAaK",
            "KAAAaK",
            "KaAAAaK",
            ".KaAAAAKK",
            "..KKaAAQQSK",
            "....KKKKKKK",
        ],
    ),
    # arm raised, fist at head height
    "raise": (
        6,
        14,
        [
            "KKKK......",
            "KSSSSK....",
            "KsSSSK....",
            "KsSSSK....",
            ".KQQK.....",
            ".KAAK.....",
            ".KaAAK....",
            ".KaAAK....",
            ".KaAAAK...",
            "..KaAAAK..",
            "...KaAAAKKK",
            "....KaAAAAK",
            ".....KaAAAK",
            "......KaAAK",
            ".......KKKK",
        ],
    ),
    # hand at the chin (thinking)
    "chin": (
        10,
        20,
        [
            "......KSSSK",
            ".....KSSSsK",
            ".....KQQQK",
            "....KAAAK",
            "...KAAAK",
            "..KAAAK",
            ".KAAAaK",
            "KAAAaK",
            "KAAaK",
            "KAAaK",
            "KAAaK",
            ".KKK",
        ],
    ),
    # arm down at the side, hand visible, holding something low
    "side": (
        10,
        24,
        [
            "...KK",
            "..KAAK",
            ".KAAAK",
            ".KAAaK",
            "KAAAaK",
            "KAAAaK",
            "KAAAaK",
            "KAAAaK",
            "KQQQQK",
            "KSSSsK",
            "KSSSsK",
            ".KKKK",
        ],
    ),
    # forearm across the body, hand at the front (writing, holding)
    "front": (
        10,
        24,
        [
            "...KK",
            "..KAAK",
            ".KAAAK",
            ".KAAaK",
            "KAAAaK",
            "KAAAaK",
            "KAAAaKKKK",
            "KaAAAAAAQKKK",
            ".KaAAAAAQSSSK",
            "..KKKKKKKSSSK",
            ".........KKK",
        ],
    ),
}

# --- faces -------------------------------------------------------------------------------

EYES: dict[str, Grid] = {
    "open": ["KKK", "wKK", "KKK", "KKK"],
    "up": ["wKK", "KKK", "KKK", "SSS"],
    "side": ["KKK", "KKw", "KKK", "KKK"],
    "wide": ["KKK", "wwK", "wKK", "KKK"],
    "blink": ["SSS", "SSS", "KKK", "SSS"],
    "sleep": ["SSS", "SSS", "KSK", "SKS"],
    "happy": ["SKS", "KSK", "SSS", "SSS"],
    "squint": ["SSS", "KKK", "KKK", "SSS"],
}

MOUTHS: dict[str, Grid] = {
    "smile": ["SKSSKS", "SSKKSS", "SSSSSS"],
    "open": ["SKKKKS", "SKMMKS", "SSKKSS"],
    "o": ["SSKKSS", "SKMMKS", "SSKKSS"],
    "flat": ["SSSSSS", "SKKKKS", "SSSSSS"],
    "frown": ["SSKKSS", "SKSSKS", "SSSSSS"],
    "small": ["SSSSSS", "SSKKSS", "SSSSSS"],
}

GLASSES: Grid = [  # head-local, placed at (8, 11)
    "DDDDD..DDDDD",
    "D...D..D...D",
    "D...DDDD...D",
    "D...D..D...D",
    "D...D..D...D",
    "DDDDD..DDDDD",
]

# --- props and effects (absolute frame coordinates are given where used) ---------------

WRENCH_UP: Grid = [
    "KK...KK",
    "KEK.KEK",
    "KEEKEEK",
    ".KEEEeK",
    "..KEeK.",
    "..KEeK.",
    "..KEeK.",
    "..KEeK.",
]
WRENCH_TILT: Grid = [
    "..KK.....",
    ".KEK.KK..",
    "KEEKKEK..",
    "KEEEEEK..",
    ".KKEEeKK.",
    "...KKEeK.",
    ".....KEeK",
    "......KEK",
]
METER: Grid = ["KKKK", "KVUK", "KEEK", "KKKK"]
TABLET_CHECK: Grid = [
    "KKKKKKKKK",
    "KDDDDDDDK",
    "KDNNNNNDK",
    "KDNNNNYDK",
    "KDNNNYNDK",
    "KDYNYNNDK",
    "KDNYNNNDK",
    "KDNNNNNDK",
    "KDNNNNNDK",
    "KDDDEDDDK",
    "KKKKKKKKK",
]
TABLET_ASK: Grid = [
    "KKKKKKKKK",
    "KDDDDDDDK",
    "KDNYYYNDK",
    "KDYNNNYDK",
    "KDNNNYNDK",
    "KDNNYNNDK",
    "KDNNYNNDK",
    "KDNNNNNDK",
    "KDNNYNNDK",
    "KDDDEDDDK",
    "KKKKKKKKK",
]
NOTEBOOK: Grid = [
    ".KEKEKEKEK.",
    "KKKKKKKKKKK",
    "KFFFFFFFFFK",
    "KfFffffffFK",
    "KFFFFFFFFFK",
    "KfFfffffFFK",
    "KFFFFFFFFFK",
    "KfFffffffFK",
    "KFFFFFFFFFK",
    "KfFfffFFFFK",
    "KFFFFFFFFFK",
    "KKKKKKKKKKK",
]
PEN: Grid = ["Y...", ".D..", "..D.", "...D"]
BULB_ON: Grid = [
    ".KKK.",
    "KYYYK",
    "KYwYK",
    "KYYYK",
    ".KYK.",
    ".KEK.",
    "..K..",
]
BULB_OFF: Grid = [
    ".KKK.",
    "KFFFK",
    "KFwFK",
    "KFFFK",
    ".KfK.",
    ".KEK.",
    "..K..",
]
BULB_RAYS: Grid = [
    "..Y.....Y..",
    "...........",
    "Y.........Y",
]
ACCENT: Grid = [  # three short dashes, like a little "!" burst
    "....Y.",
    ".Y..Y.",
    "..Y...",
    "......",
    "...YYY",
]
SPARKLE_BIG: Grid = ["..Y..", "..Y..", "YYwYY", "..Y..", "..Y.."]
SPARKLE_SMALL: Grid = [".Y.", "YwY", ".Y."]
SWEAT: Grid = [".K.", "KTK", "KTK", ".K."]
ALERT: Grid = ["KKKK", "KXXK", "KXXK", "KXXK", "KXXK", "KKKK", "KXXK", "KKKK"]
Z_SMALL: Grid = ["IIII", "..I.", ".I..", "IIII"]
Z_BIG: Grid = ["IIIII", "...I.", "..I..", ".I...", "IIIII"]
WAVE_SMALL: Grid = ["T.", ".T", ".T", "T."]
WAVE_BIG: Grid = ["T..", ".T.", "..T", "..T", "..T", ".T.", "T.."]
HOURGLASS = {
    "top": ["KKKKK", "KYYYK", ".KYK.", "..K..", ".KFK.", "KFFFK", "KKKKK"],
    "mid": ["KKKKK", "KFYFK", ".KYK.", "..Y..", ".KFK.", "KFYFK", "KKKKK"],
    "bottom": ["KKKKK", "KFFFK", ".KFK.", "..K..", ".KYK.", "KYYYK", "KKKKK"],
}
RECOVER: Grid = [  # small circular arrow
    ".VVV.",
    "V...V",
    "V..VVV",
    "V...V.",
    ".VV..",
]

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
    extras: list[tuple[Grid, int, int]] = field(default_factory=list)


def build(p: Pose) -> tuple[Canvas, dict[str, RGB]]:
    """Compose one 48x48 frame. Returns the canvas and the palette for its outfit."""
    cv = Canvas(SIZE, SIZE)
    cv.stamp(LEGS, LEGS_X, LEGS_Y)
    if p.tap:
        cv.shift_region(LEGS_X + 13, LEGS_Y + 8, LEGS_X + 23, LEGS_Y + 11, -1)
        cv.stamp(["KPPPPPPK"], LEGS_X + 13, LEGS_Y + 7)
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

    palette = {**PALETTE, **OUTFITS[p.outfit]}
    return cv, palette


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
            outfit="cardigan",
            eyes=eyes,
            mouth="small",
            glasses=True,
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
            outfit="cardigan",
            eyes="open",
            mouth="smile",
            glasses=True,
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
            outfit="vest",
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
            outfit="gold",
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
}
