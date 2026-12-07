"""The palette, and the colour slots the user can change (ADR-0021 note, 2026-12-02).

Every pixel is a key. Fixed keys keep their colour. Slot keys belong to a part the user can
recolour (hair, skin, eyes, outfit, trim, pants, shoes, the beard, and each accessory). Each
slot names its keys by role (base, shadow, highlight, outline). The companion derives the other
roles from the colour the user picks, keeping the hand-tuned offsets between the default shades.

Accessory art is drawn with the roles ``!`` (base), ``@`` (shadow), ``#`` (highlight) and ``$``
(outline); ``ACCESSORY_KEYS`` translates them to each accessory's own keys, so every accessory
has its own colour. Keys are single characters and at most 256 (one byte per indexed pixel).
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
    # beard (slot): its default is the hair's
    "2": (139, 74, 43),
    "3": (95, 48, 29),
    "4": (84, 42, 27),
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
    "Q": (251, 248, 240),  # pillow
    "k": (214, 206, 190),  # pillow shadow
    "u": (78, 112, 170),  # quilt
    "0": (58, 86, 136),  # quilt shadow
    "v": (227, 168, 50),  # quilt pattern (gold)
    "x": (246, 240, 226),  # sheet fold
    # bed decorations and night effects (fixed colours, 2026-12-06)
    "+": (176, 120, 72),  # teddy bear
    "=": (130, 84, 50),  # teddy bear shadow
    "~": (214, 240, 140),  # firefly glow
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
    "beard": {"base": "2", "shadow": "3", "outline": "4"},
    # the bed (ADR-0021 note, 2026-12-06): its wood or metal, the quilt, its pattern, the pillow
    "bed_frame": {"base": "b", "shadow": "g", "highlight": "i"},
    "quilt": {"base": "u", "shadow": "0"},
    "quilt_pattern": {"base": "v"},
    "pillow": {"base": "Q", "shadow": "k"},
}
BED_SLOTS = ["bed_frame", "quilt", "quilt_pattern", "pillow"]

ROLES = {"!": "base", "@": "shadow", "#": "highlight", "$": "outline"}

# Each accessory's default colour (base, shadow, highlight, outline).
ACCESSORY_COLOURS: dict[str, tuple[RGB, RGB, RGB, RGB]] = {
    "cape": ((70, 96, 160), (48, 66, 118), (112, 140, 200), (30, 38, 70)),
    "hat": ((196, 72, 64), (146, 46, 44), (232, 122, 104), (78, 28, 30)),
    "scarf": ((227, 168, 50), (184, 122, 30), (247, 210, 120), (96, 60, 22)),
    "glasses": ((61, 58, 74), (40, 38, 50), (110, 106, 130), (30, 28, 38)),
    "headphones": ((86, 96, 128), (58, 64, 90), (140, 150, 184), (32, 34, 52)),
    "backpack": ((112, 132, 72), (80, 98, 48), (156, 176, 110), (40, 50, 24)),
    "bow": ((232, 96, 130), (186, 62, 98), (250, 160, 186), (96, 30, 50)),
    "crown": ((245, 197, 66), (211, 154, 42), (255, 236, 150), (122, 80, 20)),
    "bandana": ((64, 140, 112), (40, 102, 80), (118, 190, 160), (22, 56, 44)),
    "earrings": ((245, 197, 66), (211, 154, 42), (255, 240, 170), (122, 80, 20)),
    # added 2026-12-06; new accessories go last so the keys of the others never move
    "cat_ears": ((72, 64, 80), (48, 42, 56), (240, 160, 172), (30, 26, 36)),
    "flower": ((196, 150, 230), (150, 106, 190), (232, 206, 250), (70, 44, 96)),
    "bowtie": ((200, 58, 70), (150, 36, 48), (236, 110, 116), (80, 20, 28)),
    "necklace": ((236, 186, 82), (196, 140, 46), (255, 228, 150), (110, 70, 24)),
    "wings": ((248, 246, 240), (206, 200, 214), (255, 255, 255), (110, 104, 130)),
    # added 2026-12-07; new accessories go last so existing palette keys stay stable
    "sunglasses": ((46, 52, 72), (24, 28, 42), (146, 194, 232), (18, 20, 32)),
    "halo": ((248, 212, 84), (214, 162, 42), (255, 246, 184), (138, 92, 22)),
    "cap": ((56, 114, 186), (38, 82, 142), (108, 164, 226), (24, 46, 84)),
}

# Accessory -> role key -> its own palette key (Latin Extended-A letters, from U+0100).
ACCESSORY_KEYS: dict[str, dict[str, str]] = {
    name: {role: chr(0x100 + 4 * i + j) for j, role in enumerate(ROLES)}
    for i, name in enumerate(ACCESSORY_COLOURS)
}
for _name, _keys in ACCESSORY_KEYS.items():
    for _role, _rgb in zip(ROLES, ACCESSORY_COLOURS[_name], strict=True):
        PALETTE[_keys[_role]] = _rgb
    SLOTS[_name] = {ROLES[r]: k for r, k in _keys.items()}


def for_accessory(name: str, art: list[str]) -> list[str]:
    """Accessory art drawn with the ``!@#$`` roles, in that accessory's own keys."""
    table = str.maketrans(ACCESSORY_KEYS[name])
    return [row.translate(table) for row in art]
