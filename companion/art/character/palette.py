"""The palette, and the colour slots the user can change (ADR-0021 note, 2026-12-02).

Every pixel is a key. Fixed keys keep their colour. Slot keys belong to a part the user can
recolour (hair, skin, eyes, outfit, trim, pants, shoes, accessories). Each slot names its keys
by role (base, shadow, highlight, outline). The companion derives the other roles from the
colour the user picks, keeping the hand-tuned offsets between the default shades.
"""

from __future__ import annotations

from pixelart import RGB

SIZE = 48

PALETTE: dict[str, RGB] = {
    "K": (43, 29, 28),  # outline, lashes, dark lines
    # hair (slot)
    "H": (139, 74, 43),
    "h": (95, 48, 29),
    "L": (184, 112, 63),
    "O": (84, 42, 27),
    # skin (slot)
    "S": (246, 207, 168),
    "s": (224, 169, 131),
    "o": (255, 228, 200),
    "m": (128, 72, 56),
    "B": (240, 154, 138),  # blush
    "M": (140, 59, 48),  # mouth inside
    # eyes (slot): the iris; "w" is the catch light
    "1": (43, 29, 28),
    "w": (255, 255, 255),
    # outfit (slot): J/A body and sleeves, j/a their shadows
    "J": (241, 232, 214),
    "j": (211, 198, 174),
    "A": (241, 232, 214),
    "a": (211, 198, 174),
    "q": (255, 252, 244),
    "Z": (72, 64, 78),
    # trim (slot): drawstrings, buttons, zips, collars, cuffs
    "d": (61, 58, 74),
    "z": (40, 38, 50),
    "8": (30, 28, 38),
    # the shirt under a cardigan or jacket (fixed), with the robot logo
    "C": (241, 232, 214),
    "c": (211, 198, 174),
    "5": (255, 252, 244),
    "6": (72, 64, 78),
    "R": (91, 97, 119),
    # pants (slot)
    "P": (52, 49, 63),
    "p": (36, 34, 45),
    "n": (78, 74, 96),
    "9": (43, 29, 28),
    # shoes (slot)
    "W": (245, 243, 238),
    "G": (154, 151, 163),
    "7": (72, 64, 78),
    # accessories (slot): cape, hat, scarf
    "!": (70, 96, 160),
    "@": (48, 66, 118),
    "#": (112, 140, 200),
    "$": (30, 38, 70),
    # fixed colours for props, effects and the bed
    "D": (61, 58, 74),  # dark details, glasses frames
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

# slot -> role -> keys. The companion paints every key of a role with that role's colour.
SLOTS: dict[str, dict[str, str]] = {
    "hair": {"base": "H", "shadow": "h", "highlight": "L", "outline": "O"},
    "skin": {"base": "S", "shadow": "s", "highlight": "o", "outline": "m"},
    "eyes": {"base": "1"},
    "outfit": {"base": "JA", "shadow": "ja", "highlight": "q", "outline": "Z"},
    "trim": {"base": "d", "shadow": "z", "outline": "8"},
    "pants": {"base": "P", "shadow": "p", "highlight": "n", "outline": "9"},
    "shoes": {"base": "W", "shadow": "G", "outline": "7"},
    "accessory": {"base": "!", "shadow": "@", "highlight": "#", "outline": "$"},
}
