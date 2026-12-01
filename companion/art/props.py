"""SPA companion prop icons (ADR-0021 §4): 24x24 cells, 4 frames each.

magnifying glass (searching), miniature computer (computer use), documents and folder
(file management), connection symbol (MCP). Original art; colors come from the character
palette so props and character match.
"""

from __future__ import annotations

from character import PALETTE
from pixelart import RGB, Canvas, Grid

SIZE = 24

MAGNIFIER: Grid = [
    "....KKKKKK........",
    "..KKEEEEEEKK......",
    ".KEEKKKKKKEEK.....",
    ".KEKTTTTTTKEK.....",
    "KEKTTTTTTTTKEK....",
    "KEKTTTTTTTTKEK....",
    "KEKTTTTTTTTKEK....",
    "KEKTTTTTTTtKEK....",
    "KEKTTTTTTttKEK....",
    ".KEKTTTTttKEK.....",
    ".KEEKKKKKKEEK.....",
    "..KKEEEEEEKKK.....",
    "....KKKKKKKDDK....",
    "...........KDDDK..",
    "............KDDDK.",
    ".............KDDDK",
    "..............KDDK",
    "...............KK.",
]
GLINTS: list[tuple[Grid, int, int]] = [
    (["ww", "w."], 4, 4),
    (["ww", "w."], 5, 4),
    (["w.", ".w"], 6, 4),
    (["ww", "w."], 5, 4),
]

LAPTOP: Grid = [
    "..KKKKKKKKKKKKKKKK..",
    "..KDDDDDDDDDDDDDDK..",
    "..KDNNNNNNNNNNNNDK..",
    "..KDNNNNNNNNNNNNDK..",
    "..KDNNNNNNNNNNNNDK..",
    "..KDNNNNNNNNNNNNDK..",
    "..KDNNNNNNNNNNNNDK..",
    "..KDNNNNNNNNNNNNDK..",
    "..KDNNNNNNNNNNNNDK..",
    "..KDDDDDDDDDDDDDDK..",
    ".KKKKKKKKKKKKKKKKKK.",
    "KEEEEEEEEEEEEEEEEEEK",
    "KEEEeeeeeeeeeeeeEEEK",
    ".KKKKKKKKKKKKKKKKKK.",
]
CODE_LINES: list[tuple[Grid, int, int]] = [  # screen-local rows inside the laptop
    (["UU.YYYY"], 5, 3),
    (["..VVV.UUU"], 5, 5),
    (["..YY.UU"], 5, 7),
]

FOLDER_BACK: Grid = [
    "KKKKKKK.............",
    "KyyyyyyKKKKKKKKKKKK.",
    "KyyyyyyyyyyyyyyyyyK.",
    "KyyyyyyyyyyyyyyyyyK.",
]
PAPER: Grid = [
    "KKKKKKKKKKKKKK",
    "KFFFFFFFFFFFFK",
    "KFffffffffFFFK",
    "KFFFFFFFFFFFFK",
    "KFfffffFFFFFFK",
    "KFFFFFFFFFFFFK",
]
FOLDER_FRONT: Grid = [
    "KKKKKKKKKKKKKKKKKKKK",
    "KYYYYYYYYYYYYYYYYYYK",
    "KYYYYYYYYYYYYYYYYYYK",
    "KYYYYYYYYYYYYYYYYYYK",
    "KYYYYYYYYYYYYYYYYYYK",
    "KyyyyyyyyyyyyyyyyyyK",
    "KKKKKKKKKKKKKKKKKKKK",
]

NODE: Grid = [".KKK.", "KUUUK", "KUwUK", "KUUUK", ".KKK."]
NODES = [(9, 3), (2, 15), (16, 15)]  # top-left corners of the three 5x5 nodes
HUB = (9, 11)


def line(cv: Canvas, x0: int, y0: int, x1: int, y1: int, key: str) -> list[tuple[int, int]]:
    """Bresenham line; returns the points so a pulse can travel along it."""
    pts = []
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    while True:
        pts.append((x0, y0))
        cv.put(x0, y0, key)
        if (x0, y0) == (x1, y1):
            return pts
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def magnifier(i: int) -> Canvas:
    cv = Canvas(SIZE, SIZE)
    ox, oy = [(2, 2), (3, 2), (3, 3), (2, 3)][i]
    cv.stamp(MAGNIFIER, ox, oy)
    glint, gx, gy = GLINTS[i]
    cv.stamp(glint, ox + gx, oy + gy)
    return cv


def computer(i: int) -> Canvas:
    cv = Canvas(SIZE, SIZE)
    ox, oy = 2, 5
    cv.stamp(LAPTOP, ox, oy)
    for art, x, y in CODE_LINES[:i]:
        cv.stamp(art, ox + x, oy + y)
    if i % 2 == 0:  # blinking cursor after the last typed line
        if i == 0:
            cx, cy = 5, 3
        else:
            art, x, cy = CODE_LINES[i - 1]
            cx = x + len(art[0]) + 1
        cv.put(ox + cx, oy + cy, "w")
    return cv


def documents(i: int) -> Canvas:
    cv = Canvas(SIZE, SIZE)
    lift = [0, 1, 2, 1][i]
    cv.stamp(FOLDER_BACK, 2, 8)
    cv.stamp(PAPER, 5, 6 - lift)
    cv.stamp(PAPER, 4, 8 - lift // 2)
    cv.stamp(FOLDER_FRONT, 2, 12)
    return cv


def mcp_connection(i: int) -> Canvas:
    cv = Canvas(SIZE, SIZE)
    hx, hy = HUB
    centers = [(x + 2, y + 2) for x, y in NODES]
    paths = [line(cv, hx + 2, hy + 2, cx, cy, "E") for cx, cy in centers]
    for x, y in NODES:
        cv.stamp(NODE, x, y)
    cv.stamp([".KKK.", "KYYYK", "KYwYK", "KYYYK", ".KKK."], hx, hy)
    for path in paths:  # a pulse travels from the hub to every node
        inner = path[3:-3]
        if inner:
            x, y = inner[min(i * len(inner) // 4, len(inner) - 1)]
            cv.put(x, y, "Y")
    return cv


PROPS = {
    "searching": magnifier,
    "computer_use": computer,
    "file_management": documents,
    "mcp_connection": mcp_connection,
}
FRAMES_PER_PROP = 4
DURATION_MS = 250


def palette() -> dict[str, RGB]:
    return dict(PALETTE)
