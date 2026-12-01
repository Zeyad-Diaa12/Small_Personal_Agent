"""Body parts, faces, props held in hand and effects, drawn as text grids."""

from __future__ import annotations

from pixelart import Grid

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
