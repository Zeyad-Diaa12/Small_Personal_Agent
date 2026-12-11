"""Accessories the user can add (ADR-0021 note): fifteen items, each with its own colour.

Each accessory is drawn as one or more layers for every frame from that frame's ``Pose``, so it
follows the head, the body bob and the walk. The companion stacks the enabled layers with the
body: back layers first, then the body, then the face layers, then front layers in ``FRONT``
order. Hands and props are in front of an accessory, so a front layer is cut where the frame's
arms and props are. In bed only what is on the head shows; the rest is under the quilt.

Art is drawn with the colour roles ``!@#$`` (base, shadow, highlight, outline) and translated to
the accessory's own palette keys (``palette.for_accessory``).
"""

from __future__ import annotations

from pixelart import Canvas, Grid

from character.palette import SIZE, for_accessory
from character.parts import GLASSES, TORSO_X, TORSO_Y, _row
from character.pose import Pose, cut_in_front

ACCESSORIES = [
    "hat", "cap", "crown", "halo", "bandana", "cat_ears", "bow", "flower", "headphones",
    "glasses", "sunglasses", "earrings", "scarf", "bowtie", "necklace", "cape", "backpack", "wings",
]  # fmt: skip
# Honest steady-state indicator accessories (not user cosmetics; never randomly equipped).
INDICATORS = ["watch_antenna"]
# Layer names in drawing order: BACK behind the body, FRONT in front of it (and of the face).
BACK = ["wings", "cape_back", "backpack_back"]
FRONT = [
    "backpack_front", "necklace", "scarf", "bowtie", "cape_front", "earrings", "glasses",
    "sunglasses", "bandana", "cat_ears", "hat", "cap", "flower", "bow", "crown", "halo",
    "headphones", "watch_antenna",
]  # fmt: skip
LAYERS = {
    "cape": ["cape_back", "cape_front"],
    "backpack": ["backpack_back", "backpack_front"],
    **{name: [name] for name in ACCESSORIES if name not in ("cape", "backpack")},
    **{name: [name] for name in INDICATORS},
}
# Worn on the same spot: choosing one takes the others off.
EXCLUSIVE = [
    ["hat", "cap", "crown", "bandana", "cat_ears"],
    ["glasses", "sunglasses"],
    ["scarf", "bowtie", "necklace"],
]
# On the head, so they still show in bed.
HEAD_ITEMS = {
    "hat",
    "cap",
    "crown",
    "halo",
    "bandana",
    "cat_ears",
    "bow",
    "flower",
    "headphones",
    "earrings",
    "watch_antenna",
}


# A knitted beanie with a pom-pom, head-local (28 wide). It covers the hair down to the brim on
# every hairstyle (the generator checks this).
HAT: Grid = [
    _row(13, "$$$"),
    _row(12, "$###$"),
    _row(12, "$#!!$"),
    _row(6, "$$$$$$$$!!$$$$$$$"),
    _row(5, "$##!!!!!!!!!!!!!!!!$"),
    _row(4, "$#!!!!!!!!!!!!!!!!!!!$"),
    _row(3, "$#!!!!!!!!!!!!!!!!!!!!@$"),
    _row(2, "$@@@@@@@@@@@@@@@@@@@@@@@@$"),
    _row(2, "$@!@!@!@!@!@!@!@!@!@!@!@@$"),
    _row(2, "$$$$$$$$$$$$$$$$$$$$$$$$$$"),
]
HAT_ROWS = len(HAT) - 1  # head rows the hat covers (its last row is the brim's edge)

# A small crown with three points and a red jewel, resting on top of the hair (head-local).
CROWN: Grid = [
    _row(8, "$....$$....$"),
    _row(8, "$$..$##$..$$"),
    _row(8, "$#$$!!!!$$#$"),
    _row(8, "$!!!!rr!!!!$"),
    _row(8, "$#!!!!!!!!@$"),
    _row(8, "$$$$$$$$$$$$"),
]

# A headband across the top of the forehead, knotted at the right with two short tails.
BANDANA: Grid = [
    _row(0, ""),
    _row(0, ""),
    _row(0, ""),
    _row(0, ""),
    _row(0, ""),
    _row(0, ""),
    _row(3, "$" * 22),
    _row(2, "$#" + "!" * 21 + "$"),
    _row(2, "$" + "!#" * 11 + "$$$", 30),
    _row(2, "$" + "@" * 22 + "$!@$", 30),
    _row(2, "$" * 24 + "$!$", 30),
    _row(25, "$@$", 30),
    _row(25, "$$", 30),
]

# A bow on the right of the head: two loops and a knot (head-local).
BOW: Grid = [
    _row(0, ""),
    _row(18, "$$...$$"),
    _row(17, "$#!$.$!#$"),
    _row(17, "$!!!$!!!$"),
    _row(17, "$!!$#$!!$"),
    _row(17, "$@!!$!!@$"),
    _row(17, "$@@$.$@@$"),
    _row(18, "$$...$$"),
]

# Headphones: a band over the head and a cup over each ear (head-local).
HEADPHONES: Grid = [
    _row(0, ""),
    _row(8, "$$$$$$$$$$$$"),
    _row(6, "$$!!!!!!!!!!!!$$"),
    _row(4, "$$!!$$$$$$$$$$$$!!$$"),
    _row(3, "$!!$" + "." * 14 + "$!!$"),
    _row(2, "$!$" + "." * 18 + "$!$"),
    _row(2, "$!$" + "." * 18 + "$!$"),
    _row(1, "$!!$" + "." * 18 + "$!!$"),
    _row(0, "$$$$$" + "." * 18 + "$$$$$"),
    _row(0, "$#!!$" + "." * 18 + "$!!#$"),
    _row(0, "$#!!$" + "." * 18 + "$!!#$"),
    _row(0, "$!!@$" + "." * 18 + "$@!!$"),
    _row(0, "$!!@$" + "." * 18 + "$@!!$"),
    _row(0, "$!@@$" + "." * 18 + "$@@!$"),
    _row(0, "$$$$$" + "." * 18 + "$$$$$"),
]

# A small drop below each ear (head-local).
EARRINGS: Grid = [
    *[_row(0, "")] * 17,
    _row(2, ".$." + "." * 18 + ".$."),
    _row(2, "$#$" + "." * 18 + "$#$"),
    _row(2, "$!$" + "." * 18 + "$!$"),
    _row(2, ".$." + "." * 18 + ".$."),
]

# A scarf around the neck with one end hanging down the front, torso-local (24 wide).
SCARF: Grid = [
    _row(0, "", 24),
    _row(6, "$!!!!!!!!!!!$", 24),
    _row(5, "$!@!@!@!@!@!@!$", 24),
    _row(5, "$@@@@@@@@@@@@@$", 24),
    _row(8, "$!!$", 24),
    _row(8, "$!@$", 24),
    _row(8, "$!!$", 24),
    _row(8, "$@!$", 24),
    _row(8, "$#!$", 24),
    _row(8, "$$$$", 24),
    _row(8, "#.#.", 24),
]


def _cape_back() -> Grid:
    """The cape behind the body: from the shoulders to below the knees, widening, with folds."""
    rows = []
    height = 20
    for i in range(height):
        left, right = 10 - i // 5, 37 + i // 5
        width = right - left + 1
        if i == height - 1:
            rows.append(_row(left, "$" * width, SIZE))
            continue
        inner = "".join(
            "#" if x == 1 else "@" if (x - 2) % 6 == 0 and i > 3 else "!" for x in range(width - 2)
        )
        rows.append(_row(left, "$" + inner + "$", SIZE))
    return rows


CAPE_BACK = _cape_back()
CAPE_BACK_Y = TORSO_Y - 1
# The cape's collar on the shoulders, with two gold clasps, torso-local (24 wide).
CAPE_FRONT: Grid = [
    "...$!!!$........$!!!$...",
    "..$!!!!$........$!!!!$..",
    "..$##$YY........YY$##$..",
    "......yy........yy......",
]


def _backpack_back() -> Grid:
    """The bag behind the body: its top shows above the shoulders, its sides beside the arms."""
    rows = [_row(4, "$" * 20, SIZE), _row(2, "$$" + "#" * 2 + "!" * 17 + "@" + "$$", SIZE)]
    rows += [_row(1, "$#" + "!" * 22 + "@$", SIZE) for _ in range(10)]
    rows += [_row(1, "$" + "@" * 24 + "$", SIZE), _row(2, "$" * 24, SIZE)]
    return rows


BACKPACK_BACK = _backpack_back()
BACKPACK_BACK_X, BACKPACK_BACK_Y = 10, TORSO_Y - 2
# The straps over the shoulders with metal buckles, torso-local (24 wide).
BACKPACK_FRONT: Grid = [
    *[_row(4, "$!$" + "." * 10 + "$!$", 24)] * 5,
    _row(4, "EeE" + "." * 10 + "EeE", 24),
    *[_row(4, "$@$" + "." * 10 + "$@$", 24)] * 4,
]


def _mirror(rows: Grid) -> Grid:
    return [r[::-1] for r in rows]


def _merge(*grids: Grid) -> Grid:
    """Grids of the same size on top of each other (later ones win)."""
    out = [list(r) for r in grids[0]]
    for g in grids[1:]:
        for y, row in enumerate(g):
            for x, k in enumerate(row):
                if k != ".":
                    out[y][x] = k
    return ["".join(r) for r in out]


# Cat ears poking up through the hair, the inside lighter (head-local).
_EAR: Grid = [
    _row(5, "$"),
    _row(5, "$$"),
    _row(5, "$#$"),
    _row(5, "$##$"),
    _row(5, "$#!!$"),
    _row(5, "$!#!!$"),
    _row(5, "$!!!!@$"),
]
CAT_EARS: Grid = _merge(_EAR, _mirror(_EAR))

# A flower clip on the left of the head: four petals round a yellow middle (head-local).
FLOWER: Grid = [
    _row(0, ""),
    _row(0, ""),
    _row(0, ""),
    _row(1, ".$$.$$."),
    _row(1, "$#!$!!$"),
    _row(1, "$!!Y!@$"),
    _row(1, ".$YyY$."),
    _row(1, "$!!Y!@$"),
    _row(1, "$!@$@@$"),
    _row(1, ".$$.$$."),
]

# A bow tie at the collar, torso-local (24 wide).
BOWTIE: Grid = [
    _row(0, "", 24),
    _row(0, "", 24),
    _row(8, "$$....$$", 24),
    _row(8, "$#!$$!!$", 24),
    _row(8, "$!!!!!@$", 24),
    _row(8, "$!@$$@@$", 24),
    _row(8, "$$....$$", 24),
]

# A thin chain round the neck with a small gem, torso-local (24 wide).
NECKLACE: Grid = [
    _row(0, "", 24),
    _row(0, "", 24),
    _row(8, "@" + "." * 6 + "@", 24),
    _row(8, "@" + "." * 6 + "@", 24),
    _row(9, "@....@", 24),
    _row(10, "@..@", 24),
    _row(11, "@@", 24),
    _row(10, "$##$", 24),
    _row(10, "$TT$", 24),
    _row(10, "$tT$", 24),
    _row(11, "$$", 24),
]

# Feathered wings behind the shoulders; the left one, mirrored for the right (frame-local).
_WING: Grid = [
    "..........$$.",
    "........$$#$.",
    "......$$#!!$.",
    "....$$#!!!!$.",
    "...$#!!!!@!$.",
    "..$#!!!!@!!!$",
    ".$#!!!@!!!@!$",
    ".$!!!@!!!@!!$",
    "$#!!@!!!@!!!$",
    "$!!@!!@!!!$$.",
    "$!!!!@!!$$...",
    ".$!!@!$$.....",
    ".$!!$$.......",
    "..$$.........",
]
WING_X, WING_Y = 2, TORSO_Y - 3
WINGS: Grid = _merge(
    [_row(WING_X, r, SIZE) for r in _WING],
    _mirror([_row(WING_X, r, SIZE) for r in _WING]),
)

# Sleek dark sunglasses with diagonal lens highlights, head-local at (8, 11) like GLASSES.
SUNGLASSES: Grid = [
    "$$$$$$$$$$$$",
    "$#!!@$$#!!@$",
    "$!#!!$$!#!!$",
    "$!!@!$$!!@!$",
    ".$@@@..@@@.$",
    "..$$$..$$$..",
]

# A golden halo resting lightly above the crown (head-local).
HALO: Grid = [
    _row(8, "..$$$$$$$$.."),
    _row(7, ".$$##!!!!##$$."),
    _row(7, ".$!@$$$$$$@!$."),
    _row(8, "..$$$$$$$$.."),
]

# A baseball cap with a side visor (head-local).
CAP: Grid = [
    _row(12, "$$$$"),
    _row(8, "$$$$####$$$$"),
    _row(6, "$$##!!!!!!!!$$"),
    _row(5, "$#!!!!!!!!!!!!$"),
    _row(4, "$#!!!!!!!!!!!!!@$"),
    _row(3, "$#!!!!!!!!!!!!!!@$"),
    _row(2, "$@@@@@@@@@@@@@@@@@@@@@@$"),
    _row(2, "$!!!!!!!!!!!!!!!!!!!!@@@@$", 30),
    _row(2, "$$$$$$$$$$$$$$$$$$$$$$$$$$", 30),
]

# Static, non-blinking watch indicator antenna (head-local; fixed palette keys, shown only
# as a steady state when watches are enabled).
WATCH_ANTENNA: Grid = [
    _row(21, ".KKK."),
    _row(21, "KTwTK"),
    _row(21, ".KKK."),
    _row(22, "KEK"),
    _row(22, "KeK"),
    _row(21, "KKEKK"),
]

_HEAD_ART: dict[str, Grid] = {
    "hat": HAT, "cap": CAP, "crown": CROWN, "halo": HALO, "bandana": BANDANA, "bow": BOW,
    "headphones": HEADPHONES, "earrings": EARRINGS, "cat_ears": CAT_EARS, "flower": FLOWER,
}  # fmt: skip


def layers(p: Pose) -> dict[str, Canvas]:
    """Every accessory layer of one frame, already cut where hands and props are in front."""
    out = {name: Canvas(SIZE, SIZE) for name in BACK + FRONT}
    hx, hy = p.head_at()
    for name, art in _HEAD_ART.items():
        out[name].stamp(for_accessory(name, art), hx, hy)
    out["watch_antenna"].stamp(WATCH_ANTENNA, hx, hy)
    if not p.bed:
        ty = TORSO_Y + p.body_dy
        out["cape_back"].stamp(for_accessory("cape", CAPE_BACK), 0, CAPE_BACK_Y + p.body_dy)
        out["cape_front"].stamp(for_accessory("cape", CAPE_FRONT), TORSO_X, ty)
        out["backpack_back"].stamp(
            for_accessory("backpack", BACKPACK_BACK), BACKPACK_BACK_X, BACKPACK_BACK_Y + p.body_dy
        )
        out["backpack_front"].stamp(for_accessory("backpack", BACKPACK_FRONT), TORSO_X, ty)
        out["scarf"].stamp(for_accessory("scarf", SCARF), TORSO_X, ty)
        out["bowtie"].stamp(for_accessory("bowtie", BOWTIE), TORSO_X, ty)
        out["necklace"].stamp(for_accessory("necklace", NECKLACE), TORSO_X, ty)
        out["wings"].stamp(for_accessory("wings", WINGS), 0, WING_Y + p.body_dy)
        out["glasses"].stamp(for_accessory("glasses", GLASSES), hx + 8, hy + 11)
        out["sunglasses"].stamp(for_accessory("sunglasses", SUNGLASSES), hx + 8, hy + 11)
    for name in FRONT:
        cut_in_front(out[name], p)
    return out
