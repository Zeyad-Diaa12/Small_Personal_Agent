"""Companion sprite size test: base pose and a prop pose at 32x32 and 48x48.

Hand-drawn pixel grids (one character per pixel), rendered with the standard library only.
Writes four PNGs next to this file. Run: python render.py
"""

import struct
import zlib
from pathlib import Path

HERE = Path(__file__).parent
BG = (40, 44, 52, 255)
FRAME = (30, 33, 40, 255)

PALETTE: dict[str, tuple[int, int, int] | None] = {
    ".": None,
    "K": (43, 29, 28),  # outline, eyes
    "H": (139, 74, 43),  # hair
    "h": (95, 48, 29),  # hair shadow
    "L": (184, 112, 63),  # hair highlight
    "S": (246, 207, 168),  # skin
    "s": (224, 169, 131),  # skin shadow
    "B": (240, 154, 138),  # blush
    "w": (255, 255, 255),  # eye highlight
    "M": (140, 59, 48),  # mouth
    "C": (241, 232, 214),  # hoodie
    "c": (211, 198, 174),  # hoodie shadow
    "D": (61, 58, 74),  # drawstrings, handle
    "R": (91, 97, 119),  # robot logo
    "P": (52, 49, 63),  # pants
    "p": (36, 34, 45),  # pants shadow
    "W": (245, 243, 238),  # sneakers
    "G": (154, 151, 163),  # sneaker grey
    "Y": (245, 197, 66),  # accent
    "T": (159, 216, 224),  # lens glass
    "g": (255, 255, 255),  # lens glint
}

BASE_32 = [
    "",
    "................KK",
    "...............KLHK",
    "...........KKKKHHKKK",
    ".........KKHHHHHHHHHKK",
    "........KHHHLHHHHHHLHHK",
    ".......KHHHHHHHHHHHHHHHK",
    ".......KHHLHHHHHHHHLHHHHK",
    ".......KHHSShHSSSShSSHHHK",
    ".......KHSSSSSSSSSSSSSSHK",
    ".......KHSSwKSSSSSSwKSSHK",
    ".......KHSSKKSSSSSSKKSSHK",
    ".......KHSBBSSSMMSSSBBSHK",
    "........KsSSSSSSSSSSSSsK",
    "........KcKKssSSSSssKKcK",
    ".......KCCCKDsssssDKCCCK",
    "......KCCCCCcDCCCCDcCCCCK",
    "......KCCKCCCDCCCCDCCKCCK",
    "......KCCKCCCCRRRRCCCCKCCK",
    "......KCCKCCCCRYYRCCCCKCCK",
    "......KcCKCCCCCCCCCCCCKCcK",
    "......KcCKCcKKKKKKKKcCKCcK",
    ".......KKKcCSKccccKSCcKKK",
    ".........KPPPPPPPPPPPPK",
    ".........KPPpPPPKPPPpPK",
    ".........KPPpPPKKPPpPPK",
    ".........KPPPPPK.KPPPPK",
    ".........KPPPPK..KPPPPK",
    "........KWWWGK...KGWWWK",
    "........KWWWWK...KWWWWK",
    "........KKKKKK...KKKKKK",
]

BASE_48 = [
    "",
    "......................KKK",
    ".....................KLHHK",
    "....................KHHKK",
    "...............KKKKKHHKKKKK",
    ".............KKHHHHHHHHHHHHKK",
    "...........KKHHHHLLHHHHHLHHHHKK",
    "..........KHHHLLHHHHHHHHHLLHHHHK",
    ".........KHHHHHHHHHHHHHHHHHHHHHHK",
    "........KHHHHHHhHHHHHHHHhHHHHHHHHK",
    "........KHHHLHhHHHHHHHHhHHHHLHHHHK",
    "........KHHHHhHHSHHHHHhSSHHHhHHHHK",
    "........KHHHhHSSSShHSSSSSSShSSHHHHK",
    "........KHHhSSSSSSSSSSSSSSSSSSShHHK",
    "........KHHSSSSSSSSSSSSSSSSSSSSSHHK",
    "........KHSSSSKKSSSSSSSSSSKKSSSSSHK",
    "........KHSSSSwKKSSSSSSSSwKKSSSSSHK",
    "........KHSSSSKKKSSSSSSSSKKKSSSSSHK",
    "........KHSSSSKKKSSSSSSSSKKKSSSSSHK",
    "........KHSSBBBSSSSSSSSSSSSSBBBSSHK",
    "........KHSSSSSSSSSKSSSKSSSSSSSSSHK",
    ".........KsSSSSSSSSSKKKSSSSSSSSSsK",
    "..........KsSSSSSSSSSSSSSSSSSSSsK",
    "..........KcKKssSSSSSSSSSSSsKKcK",
    ".........KcCCcKKsssssssssKKcCCcK",
    "........KCCCCCcKDsssssssDKcCCCCCK",
    ".......KCCCCCCCcDKCCCCCKDcCCCCCCCK",
    "......KCCCCCCCCCCDCCCCCCDCCCCCCCCCK",
    "......KCCCKCCCCCCDCCCCCCDCCCCCCKCCCK",
    "......KCCCKCCCCCCDCCRRCCDCCCCCCKCCCK",
    "......KCCCKCCCCCCCRRRRRRCCCCCCCKCCCK",
    "......KCCCKCCCCCCCRYRRYRCCCCCCCKCCCK",
    "......KcCCKCCCCCCCRRRRRRCCCCCCCKCCcK",
    "......KcCCKCCCCCRRCRCRRCRRCCCCCKCCcK",
    "......KcCCKCCCCCRCRCRRCRCRCCCCCKCCcK",
    "......KcCCKCcCCCRRCRRCCRCRCCCcCKCCcK",
    "......KccCKCcKKKKKKKKKKKKKKKKcCKCccK",
    ".......KccKCcKSSKccccccccKSSKcCKccK",
    "........KKKKccKKKccccccccKKKccKKKK",
    "..........KPPPPPPPPPPPPPPPPPPPPK",
    "..........KPPPpPPPPPPPPPPPPPpPPK",
    "..........KPPPpPPPPPPKKPPPPPpPPK",
    "..........KPPpPPPPPPK..KPPPPPpPK",
    "..........KPPPPPPPPPK..KPPPPPPPK",
    "..........KPPPPPPPPK...KPPPPPPPK",
    ".........KWWWWWGGWK.....KWGGWWWWK",
    ".........KWWWWWWWWK.....KWWWWWWWK",
    ".........KKKKKKKKKK.....KKKKKKKKK",
]

LENS_32 = [
    ".....KKK",
    "....KTgTK",
    "....KTTTK",
    "....KTTTK",
    ".....KKK",
    "....KD",
    "..KSSK",
    "..KSSK",
    "..KCCK",
    ".KCCK",
    "CCCK",
]

LENS_48 = [
    "......KKKKK",
    ".....KTTTTgK",
    "....KTTTTTggK",
    "....KTTTTTTgK",
    "....KTTTTTTTK",
    "....KTTTTTTTK",
    ".....KTTTTTK",
    "......KKKKK",
    ".....KDK",
    "....KDK",
    "..KKSSK",
    ".KSSSSSK",
    ".KSSSSSK",
    "..KCCCK",
    "..KCCCCK",
    ".KCCCCK",
    "KCCCCK",
    "CCCCK",
    "CCCK",
]


Grid = list[str]
NO_CLEAR = (0, 0, -1, -1)


def pad(rows: Grid, n: int) -> Grid:
    """Right-pad rows to n columns and add empty rows up to n."""
    for i, r in enumerate(rows):
        if len(r) > n:
            raise ValueError(f"row {i} is {len(r)} wide, max {n}")
    out = [r.ljust(n, ".") for r in rows]
    return out + ["." * n] * (n - len(out))


def stamp(rows: Grid, x0: int, y0: int, art: Grid, clear: tuple[int, int, int, int]) -> Grid:
    """Clear a rectangle (x0, y0, x1, y1), then draw art at (x0, y0); '.' is see-through."""
    g = [list(r) for r in rows]
    cx0, cy0, cx1, cy1 = clear
    for y in range(cy0, cy1 + 1):
        for x in range(cx0, cx1 + 1):
            g[y][x] = "."
    for dy, line in enumerate(art):
        for dx, ch in enumerate(line):
            if ch != ".":
                g[y0 + dy][x0 + dx] = ch
    return ["".join(r) for r in g]


def lens_pose_32() -> Grid:
    g = stamp(pad(BASE_32, 32), 22, 6, LENS_32, (22, 17, 25, 22))
    g = stamp(g, 19, 22, ["c..K"], NO_CLEAR)
    return stamp(g, 20, 17, ["CK"] * 4 + ["cK"] * 2, NO_CLEAR)


def lens_pose_48() -> Grid:
    g = stamp(pad(BASE_48, 48), 33, 6, LENS_48, (32, 26, 37, 38))
    g = stamp(g, 29, 36, ["cc", "cc"], NO_CLEAR)
    return stamp(g, 31, 26, ["CK"] * 6 + ["cK"] * 6, NO_CLEAR)


def write_png(path: Path, px: list[tuple[int, int, int, int]], w: int, h: int) -> None:
    raw = b"".join(b"\x00" + bytes(c for p in px[y * w : (y + 1) * w] for c in p) for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def sheet(path: Path, items: list[tuple[Grid, int]], gap: int = 12) -> None:
    """Draw grids side by side, bottom-aligned, each at its own integer scale."""
    w = sum(len(g) * s for g, s in items) + gap * (len(items) + 1)
    h = max(len(g) * s for g, s in items) + gap * 2
    px = [FRAME] * (w * h)
    ox = gap
    for g, s in items:
        n = len(g)
        oy = h - gap - n * s
        for y in range(n * s):
            for x in range(n * s):
                c = PALETTE[g[y // s][x // s]]
                px[(oy + y) * w + ox + x] = BG if c is None else (*c, 255)
        ox += n * s + gap
    write_png(path, px, w, h)


def main() -> None:
    b32, b48 = pad(BASE_32, 32), pad(BASE_48, 48)
    l32, l48 = lens_pose_32(), lens_pose_48()
    sheet(HERE / "base-zoom.png", [(b32, 8), (b48, 8)])
    sheet(HERE / "search-zoom.png", [(l32, 8), (l48, 8)])
    sheet(HERE / "base-onscreen.png", [(b32, 2), (b32, 3), (b48, 2), (b48, 3)])
    sheet(HERE / "search-onscreen.png", [(l32, 2), (l32, 3), (l48, 2), (l48, 3)])


if __name__ == "__main__":
    main()
