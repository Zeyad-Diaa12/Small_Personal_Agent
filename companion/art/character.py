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
    # Finishing pass (light from the top left, colored outlines): see finish().
    "O": (84, 42, 27),  # hair outline
    "m": (128, 72, 56),  # skin outline
    "Z": (72, 64, 78),  # cloth outline
    "q": (255, 252, 244),  # cloth highlight
    "o": (255, 228, 200),  # skin highlight
    "n": (78, 74, 96),  # pants highlight
    "r": (232, 86, 96),  # heart
    "l": (255, 170, 176),  # heart highlight
    "b": (156, 102, 60),  # bed wood
    "g": (110, 68, 40),  # bed wood shadow
    "i": (196, 138, 86),  # bed wood highlight
    "k": (214, 206, 190),  # pillow shadow
    "u": (78, 112, 170),  # quilt
    "v": (227, 168, 50),  # quilt stitching (gold)
    "x": (246, 240, 226),  # sheet fold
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
    "dizzy": ["KSK", "SKS", "KSK", "SSS"],
}

MOUTHS: dict[str, Grid] = {
    "smile": ["SKSSKS", "SSKKSS", "SSSSSS"],
    "open": ["SKKKKS", "SKMMKS", "SSKKSS"],
    "o": ["SSKKSS", "SKMMKS", "SSKKSS"],
    "flat": ["SSSSSS", "SKKKKS", "SSSSSS"],
    "frown": ["SSKKSS", "SKSSKS", "SSSSSS"],
    "small": ["SSSSSS", "SSKKSS", "SSSSSS"],
    "wavy": ["SSSSSS", "KSKKSK", "SKSSKS"],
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
    tap_left: bool = False  # left foot lifted
    bed: bool = False  # tucked into bed (sleep scene)
    breathe: int = 0  # bed: blanket raised by this many pixels
    extras: list[tuple[Grid, int, int]] = field(default_factory=list)


def build(p: Pose) -> tuple[Canvas, dict[str, RGB]]:
    """Compose one 48x48 frame. Returns the canvas and the palette for its outfit."""
    if p.bed:
        return build_bed(p)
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


def bed() -> Frames:
    def f(breathe: int, zs: list[tuple[Grid, int, int]], mouth: str = "small") -> Pose:
        return Pose(bed=True, eyes="sleep", mouth=mouth, breathe=breathe, extras=zs)

    return [
        (f(0, [(Z_SMALL, 37, 7)]), 500),
        (f(1, [(Z_SMALL, 38, 5), (Z_BIG, 41, 0)]), 500),
        (f(1, [(Z_BIG, 41, 0)], "o"), 500),
        (f(0, [(Z_SMALL, 37, 7), (Z_BIG, 42, 1)]), 500),
    ]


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
    "walk": walk,
    "bed": bed,
}
