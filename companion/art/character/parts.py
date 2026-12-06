"""Body parts, faces, props held in hand and effects, drawn as text grids."""

from __future__ import annotations

from pixelart import Grid

# --- body parts --------------------------------------------------------------------------

TOUSLED: Grid = [  # 28 wide, placed at x=10: messy hair with a cowlick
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
    "...KhSSSSSSSSSSSSSSSSSShK...",
    "...KhSSSSSSSKSSKSSSSSSShK...",
    "....KsSSSSSSSKKSSSSSSSsK....",
    ".....KsSSSSSSSSSSSSSSsK.....",
    ".......KssSSSSSSSSssK.......",
    "........KKKKKKKKKKKK........",
]
HEAD_X, HEAD_Y = 10, 1
EYE_L, EYE_R, EYE_Y = 9, 16, 12  # head-local eye boxes are 3x4
MOUTH_X, MOUTH_Y = 11, 17  # head-local mouth box is 6x3
# Every hairstyle shares the face: rows FACE_ROWS, columns FACE_COLS of the head.
FACE_ROWS, FACE_COLS = range(11, 22), range(7, 21)


def _row(start: int, content: str, width: int = 28) -> str:
    """One grid row: ``content`` placed at column ``start`` of a transparent row."""
    row = "." * start + content
    if len(row) > width:
        raise ValueError(f"row too wide: {row!r}")
    return row.ljust(width, ".")


def _sides(row: str, left: str, right: str) -> str:
    """``row`` with its first and last columns replaced (hair falling beside the face)."""
    return left + row[len(left) : len(row) - len(right)] + right


# A neat, short cut with a side part: no cowlick, smooth on top.
NEAT: Grid = [
    _row(0, ""),
    _row(0, ""),
    _row(0, ""),
    _row(9, "KKKKKKKKKK"),
    _row(7, "KKHHHHHHHHHHKK"),
    _row(5, "KKHHHHLLLLHHHHHHKK"),
    _row(4, "KHHHHLLHHHHHHHHHHHHK"),
    _row(3, "KHHHHHHHHhHHHHHHHHHHHK"),
    _row(3, "KHHHHHHHhHHHHHHHHHHHHK"),
    _row(2, "KHHHHHHHhSSSSHHHHHHHHhHK"),
    _row(2, "KHHhSSSSSSSSSSSSSSSShHHK"),
    *TOUSLED[11:],
]

# A rounded bob: full on top, a fringe across the forehead, falling to the jaw on both sides.
BOB: Grid = [
    _row(0, ""),
    _row(0, ""),
    _row(0, ""),
    _row(9, "KKKKKKKKKK"),
    _row(6, "KKHHHLLLHHHHHHKK"),
    _row(4, "KKHHLLHHHHHHHHHHHHKK"),
    _row(3, "KHHLLHHHHHHHHHHHHHHHHK"),
    _row(2, "KHHHHHHHHHHHHHHHHHHHHHHK"),
    _row(1, "KHHHHhHHHHHHHHHHHHHHHHhHHK"),
    _row(1, "KHHHhHHhHHHHHHHHhHHHHHhHHK"),
    _row(1, "KHHhHHhHhHhHHhHhHhHHhHHhHK"),
    *[_sides(r, "..KHHh", "hHHK..") for r in TOUSLED[11:16]],
    *[_sides(r, ".KHHHh", "hHHHK.") for r in TOUSLED[16:20]],
    _sides(TOUSLED[20], ".KHHhh", "hhHHK."),
    _sides(TOUSLED[21], "..KKKK", "KKKK.."),
]

HEAD = TOUSLED  # every hairstyle is in ``hair.HEADS``

# Torsos by outfit style, 24 wide, placed at x=12, y=22. J/j is the outfit, d/z the trim, C/c
# the shirt underneath with the robot logo R.
TORSOS: dict[str, Grid] = {
    "hoodie": [
        "....KJJK........KJJK....",
        "...KJJJjKssssssKjJJJK...",
        "..KjJJJdKssssssKdJJJjK..",
        "..KjJJJdJjKKKKjJdJJJjK..",
        "..KjJJJdJJJJJJJJdJJJjK..",
        "..KjJJJdJJJRRJJJdJJJjK..",
        "..KjJJJdJRRRRRRJdJJJjK..",
        "..KjJJJJJRJRRJRJJJJJjK..",
        "..KjJJJJJRRRRRRJJJJJjK..",
        "..KjJJJJJJJJJJJJJJJJjK..",
        "..KjJJJJJKKKKKKJJJJJjK..",
        "..KjjJJJjKjjjjKjJJJjjK..",
        "..KjjjJJjjjjjjjjJjjjK...",
        "..KKKKKKKKKKKKKKKKKKKK..",
    ],
    "tshirt": [
        "....KJJK........KJJK....",
        "...KJJJjKssssssKjJJJK...",
        "..KjJJJJKssssssKJJJJjK..",
        "..KjJJJJJdKKKKdJJJJJjK..",
        "..KjJJJJJJddddJJJJJJjK..",
        "..KjJJJJJJJRRJJJJJJJjK..",
        "..KjJJJJJRRRRRRJJJJJjK..",
        "..KjJJJJJRJRRJRJJJJJjK..",
        "..KjJJJJJRRRRRRJJJJJjK..",
        "..KjJJJJJJJJJJJJJJJJjK..",
        "..KjJJJJJJJJJJJJJJJJjK..",
        "..KjjJJJJJJJJJJJJJJjjK..",
        "..KjjjJJjjjjjjjjJjjjK...",
        "..KKKKKKKKKKKKKKKKKKKK..",
    ],
    "cardigan": [
        "....KCCK........KCCK....",
        "...KCCCcKssssssKcCCCK...",
        "..KjJJJjKssssssKjJJJjK..",
        "..KjJJJjCcKKKKcCjJJJjK..",
        "..KjJJJjCCCCCCCCjJJJjK..",
        "..KjJJJjCCCRRCCCjJJJjK..",
        "..KjJJJdCRRRRRRCjJJJjK..",
        "..KjJJJjCRCRRCRCjJJJjK..",
        "..KjJJJdCRRRRRRCjJJJjK..",
        "..KjJJJjCCCCCCCCjJJJjK..",
        "..KjJJJdCKKKKKKCjJJJjK..",
        "..KjjJJjcKccccKcjJJjjK..",
        "..KjjjJjccccccccJjjjK...",
        "..KKKKKKKKKKKKKKKKKKKK..",
    ],
    "jacket": [
        "....KJJK........KJJK....",
        "...KJJJjKssssssKjJJJK...",
        "..KjJJJdKssssssKdJJJjK..",
        "..KjJJJdCcKKKKcCdJJJjK..",
        "..KjJJJdCCCCCCCCdJJJjK..",
        "..KjJJJdCCCCCCCCdJJJjK..",
        "..KjJJJdCCCCCCCCdJJJjK..",
        "..KjJjjdCCCCCCCCdjjJjK..",
        "..KjJJJdCCCCCCCCdJJJjK..",
        "..KjJJJdCCCCCCCCdJJJjK..",
        "..KjJJJdCCCCCCCCdJJJjK..",
        "..KjjJJdccccccccdJJjjK..",
        "..KjjjJdccccccccJjjjK...",
        "..KKKKKKKKKKKKKKKKKKKK..",
    ],
}
TORSO = TORSOS["hoodie"]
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

# Rows of each arm that stay sleeve in a T-shirt; the rest of the arm becomes skin.
SLEEVE_ROWS: dict[str, range] = {
    "pocket": range(0, 4),
    "raise": range(10, 15),
    "chin": range(8, 12),
    "side": range(0, 4),
    "front": range(0, 5),
}
# The cuff key Q per outfit style: the sleeve's shadow, or the trim colour.
CUFF = {"hoodie": "a", "tshirt": "a", "cardigan": "d", "jacket": "d"}


def arm_for(name: str, style: str) -> Grid:
    """An arm for an outfit style: cuffs in that style's colour, bare forearms in a T-shirt."""
    art = [row.replace("Q", CUFF[style]) for row in ARMS[name][2]]
    if style != "tshirt":
        return art
    skin = str.maketrans({"A": "S", "a": "s", "Q": "S"})
    raw = ARMS[name][2]
    return [row if y in SLEEVE_ROWS[name] else raw[y].translate(skin) for y, row in enumerate(art)]


# --- faces -------------------------------------------------------------------------------

# "1" is the iris (the eye colour); lids, lashes and closed eyes stay dark.
EYES: dict[str, Grid] = {
    "open": ["KKK", "w11", "111", "111"],
    "up": ["w11", "111", "111", "SSS"],
    "side": ["KKK", "11w", "111", "111"],
    "wide": ["KKK", "ww1", "w11", "111"],
    "blink": ["SSS", "SSS", "KKK", "SSS"],
    "sleep": ["SSS", "SSS", "KSK", "SKS"],
    "happy": ["SKS", "KSK", "SSS", "SSS"],
    "squint": ["SSS", "KKK", "KKK", "SSS"],
    "dizzy": ["KSK", "SKS", "KSK", "SSS"],
    "heart": ["SSS", "rSr", "rrr", "SrS"],
    "star": ["SYS", "YwY", "SYS", "SSS"],
}

MOUTHS: dict[str, Grid] = {
    "smile": ["SKSSKS", "SSKKSS", "SSSSSS"],
    "open": ["SKKKKS", "SKMMKS", "SSKKSS"],
    "o": ["SSKKSS", "SKMMKS", "SSKKSS"],
    "flat": ["SSSSSS", "SKKKKS", "SSSSSS"],
    "frown": ["SSKKSS", "SKSSKS", "SSSSSS"],
    "small": ["SSSSSS", "SSKKSS", "SSSSSS"],
    "wavy": ["SSSSSS", "KSKKSK", "SKSSKS"],
    "grin": ["KKKKKK", "KMMMMK", "SKMMKS"],
}

GLASSES: Grid = [  # head-local, placed at (8, 11); "!" is the glasses' colour slot
    "!!!!!..!!!!!",
    "!...!..!...!",
    "!...!!!!...!",
    "!...!..!...!",
    "!...!..!...!",
    "!!!!!..!!!!!",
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
