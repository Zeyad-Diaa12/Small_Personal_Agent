"""The palette: shared colours and the outfit colour sets."""

from __future__ import annotations

from pixelart import RGB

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
