"""Hairstyles (ADR-0021 note, 2026-12-02): the head in front, and hair behind it for long styles.

Every head is 28 wide and placed at ``HEAD_X, HEAD_Y`` (see ``parts``). All of them share the
face (``FACE_ROWS`` x ``FACE_COLS``), so eyes, mouths and face layers fit every hairstyle. Above
the brim the hair must stay inside the beanie (the generator checks both rules).

Hair that falls behind the head or body (``BACK``) is stamped first, before the legs and torso,
so the head, body and arms cover it. Its grids are head-local and may be wider than the head.
"""

from __future__ import annotations

from pixelart import Grid

from character.parts import BOB, NEAT, TOUSLED, _row, _sides

FACE = TOUSLED[11:]  # rows 11-21: the shared face, with the jaw

# Close-cropped: a thin, textured shell of hair; the sides show skin.
BUZZ: Grid = [
    _row(0, ""),
    _row(0, ""),
    _row(0, ""),
    _row(9, "KKKKKKKKKK"),
    _row(7, "KKhHhHHhHhHhKK"),
    _row(5, "KKhHHhHHLLHHhHHhKK"),
    _row(4, "KhHHhHHLLHHHhHHhHHhK"),
    _row(3, "KhHhHHhHHHHhHHhHHHhHhK"),
    _row(3, "KHhHhHHhHHhHHhHHhHhHHK"),
    _row(3, "KhHhSSSSSSSSSSSSSShHhK"),
    _row(3, "KhhSSSSSSSSSSSSSSSShhK"),
    *[_sides(r, "...KhS", "ShK...") for r in FACE[:5]],
    *FACE[5:],
]

# Spikes in every direction, with one standing up in the middle (it fits under the pom-pom).
SPIKY: Grid = [
    ".............K..............",
    "............KLK.............",
    "............KHHK............",
    "......K...K.KHHHK.K...K.....",
    ".....KLK.KLKHHHHHKLK.KHK....",
    "....KHHHKHHHHHHLLHHHKHHHHK..",
    _row(3, "KHHHhHHHHHHHHHHHHhHHHHK"),
    _row(3, "KHHhHHHHHhHHHHhHHHHhHHK"),
    _row(2, "KHHHHhHHHHHhHHHHHhHHHHHK"),
    ".KHHhHHHSHHHSHHHSHHHSHHhHK..",
    "..KHHhSSHSSSHSSSHSSSHShHHK..",
    *FACE,
]

# Pulled back into a ponytail: smooth on top, the forehead clear, the tail behind (``BACK``).
PONYTAIL: Grid = [
    _row(0, ""),
    _row(0, ""),
    _row(0, ""),
    _row(9, "KKKKKKKKKK"),
    _row(7, "KKHHHLLLHHHHKK"),
    _row(5, "KKHHHLLHHHHHHhHHKK"),
    _row(4, "KHHHLHHHHHHHHHHhHHHK"),
    _row(3, "KHHHHHHHHHHHHHHHhHHHHK"),
    _row(3, "KHHHHHHHHHHHHHHHHhHHHK"),
    _row(2, "KHHhSSSSSSSSSSSSSSSShHHK"),
    _row(2, "KHhSSSSSSSSSSSSSSSSSShHK"),
    *[_sides(r, "..KHhS", "ShHK..") for r in FACE[:5]],
    *FACE[5:],
]

# Long and straight with a centre part, falling past the shoulders (the rest is in ``BACK``).
LONG: Grid = [
    _row(0, ""),
    _row(0, ""),
    _row(0, ""),
    _row(9, "KKKKKKKKKK"),
    _row(7, "KKHLHHhhHHLHKK"),
    _row(5, "KKHHLLHHhhHHLLHHKK"),
    _row(4, "KHHLHHHHHhhHHHHHLHHK"),
    _row(3, "KHHLHHHHHHhhHHHHHHLHHK"),
    _row(2, "KHHHHHHHHhSSSShHHHHHHHHK"),
    _row(1, "KHHHHHhHHhSSSSSShHHhHHHHHK"),
    _row(1, "KHHhHhSSSSSSSSSSSSSShHhHHK"),
    *[_sides(r, "KHHHHh", "hHHHHK") for r in FACE[:9]],
    *FACE[9:],
]

# Big and round, with curls along the edge and puffs beside the cheeks.
CURLY: Grid = [
    _row(0, ""),
    _row(0, ""),
    _row(0, ""),
    _row(6, "KKK.KKKK.KKKK.KKK"),
    _row(5, "KLHHKLHHHKLHHHKLHHK"),
    _row(4, "KHHLHHHLHHhHLHHhHLHHK"),
    _row(3, "KhHHHhHHLHHHHHLHHhHHHhK"),
    _row(2, "KHHLHHHhHHHHhHHHHhHHLHHK"),
    _row(1, "KHhHHHLHHhHHHHHHhHHLHHHhHK"),
    _row(1, "KHHHhHHSHHHhHHhHHHSHHhHHHK"),
    _sides(TOUSLED[10], ".KHHHh", "hHHHK."),
    _sides(FACE[0], "KHHLHh", "hHLHHK"),
    _sides(FACE[1], ".KHHHh", "hHHHK."),
    _sides(FACE[2], "KHLHHh", "hHHLHK"),
    _sides(FACE[3], ".KHHHh", "hHHHK."),
    _sides(FACE[4], "KHHLHh", "hHLHHK"),
    _sides(FACE[5], ".KHHh", "hHHK."),
    _sides(FACE[6], "..KHh", "hHK.."),
    _sides(FACE[7], "..KK", "KK.."),
    *FACE[8:],
]

HEADS: dict[str, Grid] = {
    "tousled": TOUSLED,
    "neat": NEAT,
    "bob": BOB,
    "spiky": SPIKY,
    "ponytail": PONYTAIL,
    "long": LONG,
    "buzz": BUZZ,
    "curly": CURLY,
}


def _long_back() -> Grid:
    """Behind the head and shoulders: only the parts beside the jaw, neck and arms show."""
    rows = [_row(0, "", 28)] * 16
    for _ in range(16, 28):
        rows.append("K" + "".join("h" if x in (4, 21) else "H" for x in range(1, 27)) + "K")
    rows.append("KHhHHhK" + "." * 14 + "KhHHhHK")
    rows.append(".KK.KK." + "." * 14 + ".KK.KK.")
    return rows


# The ponytail, tied with a gold band at the back of the head and swinging out to the right.
PONYTAIL_BACK: Grid = [
    _row(0, "", 34),
    _row(0, "", 34),
    _row(0, "", 34),
    _row(23, "KKK", 34),
    _row(22, "KHHLK", 34),
    _row(23, "KYYHK", 34),
    _row(24, "KyYHHK", 34),
    _row(25, "KHLHHK", 34),
    _row(26, "KHHLHK", 34),
    _row(26, "KHHHhHK", 34),
    _row(27, "KHHhHK", 34),
    _row(27, "KHHhHK", 34),
    _row(27, "KHhHHK", 34),
    _row(27, "KHhHK", 34),
    _row(27, "KhHHK", 34),
    _row(28, "KhHK", 34),
    _row(28, "KhHK", 34),
    _row(28, "KhK", 34),
    _row(29, "K", 34),
]

BACK: dict[str, Grid] = {"long": _long_back(), "ponytail": PONYTAIL_BACK}
