"""SPA companion prop icons (ADR-0021 §4): 24x24 cells, 4 frames each.

magnifying glass (searching), miniature computer (computer use), documents and folder
(file management), connection symbol (MCP), browser window (browsing), cloud badge (ADR-0043),
ringing bell (proactive notice), effort spark (ADR-0056 deep thinking), memory notebook, and
hourglass (wait tools). Original art; colors come from the character palette so props and
character match.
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


BROWSER_WIN: Grid = [
    "KKKKKKKKKKKKKKKKKKKK",
    "KXKYKVKDDDDDDDDDDDDK",
    "KKKKKKKKKKKKKKKKKKKK",
    "KEKFFFFFFFFFFFFFFKEK",
    "KKKKKKKKKKKKKKKKKKKK",
    "KFFFFFFFFFFFFFFFFFFK",
    "KFFUUUUUUUFFFFFFFFFK",
    "KFFFFFFFFFFFFFFFFFFK",
    "KFFffffffFFTTTTTFFFK",
    "KFFfffffFFFTTTTTFFFK",
    "KFFffffffFFTTTTTFFFK",
    "KFFFFFFFFFFFFFFFFFFK",
    "KFFffffffffffFFFFFFK",
    "KFFFFFFFFFFFFFFFFFFK",
    "KKKKKKKKKKKKKKKKKKKK",
]
CURSOR: Grid = [
    "K...",
    "KK..",
    "KwK.",
    "KwwK",
    "K.KK",
]

CLOUD_SHAPE: Grid = [
    "......KKKKKK........",
    "....KKwwwwwwKK......",
    "...KwwFFFFFFwwK.....",
    "..KwFFFFFFFFFFwKKKK.",
    ".KwwFFFFFFFFFFFFwwKK",
    "KwwFFFFFFFFFFFFFFFwK",
    "KwFFFFFFFFFFFFFFFFFK",
    "KFFTTTTTTTTTTTTTTFFK",
    "KFFttttttttttttttFFK",
    ".KKKKKKKKKKKKKKKKKK.",
]

BELL_BODY: Grid = [
    ".....KKKK.....",
    "....KYYYYK....",
    "...KYwYYYYK...",
    "..KYwYYYYYYK..",
    "..KYYYYYYYyk..",
    "..KYYYYYYYyk..",
    ".KYYYYYYYYyyK.",
    "KYYYYYYYYYYyyK",
    "KKKKKKKKKKKKKK",
]
BELL_RING_L: Grid = ["Y.", ".Y", ".Y", "Y."]
BELL_RING_R: Grid = [".Y", "Y.", "Y.", ".Y"]

MEMORY_BOOK: Grid = [
    "..KKKKKKKKKKKKKKKK..",
    ".KbbKFFFFFFFFFFFFFK.",
    ".KbgKFffffffffFFFFK.",
    "KKbgKFFFFFFFFFFFFFK.",
    ".KbgKFfffffffFFFFFK.",
    ".KbgKFFFFFFFFFFFFFK.",
    "KKbgKFffffffffFFFFK.",
    ".KbgKFFFFFFFFFFFFFK.",
    ".KbgKFfffffFFFFFFFK.",
    "KKbgKFFFFFFFFFFFFFK.",
    ".KbgKFFFFFFFFFFFFFK.",
    ".KbbKKKKKKKKKKKKKKK.",
    "..KKKK........KrK...",
    "..............KrK...",
    "..............K.K...",
]

HOURGLASS_FRAME: Grid = [
    "KKKKKKKKKKKKKK",
    "KbbbbbbbbbbbbK",
    ".KKKKKKKKKKKK.",
    "..KTTTTTTTTK..",
    "..KTTTTTTTTK..",
    "...KTTTTTTK...",
    "....KTTTTK....",
    ".....KTTK.....",
    "....KTTTTK....",
    "...KTTTTTTK...",
    "..KTTTTTTTTK..",
    "..KTTTTTTTTK..",
    ".KKKKKKKKKKKK.",
    "KbbbbbbbbbbbbK",
    "KKKKKKKKKKKKKK",
]


def browser(i: int) -> Canvas:
    cv = Canvas(SIZE, SIZE)
    cv.stamp(BROWSER_WIN, 2, 4)
    cx, cy = [(7, 10), (11, 11), (14, 12), (11, 10)][i]
    if i == 2:
        cv.put(cx - 1, cy - 1, "Y")
        cv.put(cx + 1, cy - 1, "Y")
    cv.stamp(CURSOR, cx, cy)
    return cv


def cloud(i: int) -> Canvas:
    cv = Canvas(SIZE, SIZE)
    dy = [0, -1, 0, 1][i]
    cv.stamp(CLOUD_SHAPE, 2, 7 + dy)
    # Subtle pulsing signal dots beneath the cloud so cloud-model activity reads clearly.
    dots = [(8, 19), (12, 19), (16, 19)]
    for idx, (dx, y) in enumerate(dots):
        color = "U" if idx == i % 3 else "T"
        cv.stamp(["KK", f"K{color}"], dx - 1, y - 1)
    return cv


def watch_bell(i: int) -> Canvas:
    cv = Canvas(SIZE, SIZE)
    dx = [0, -1, 0, 1][i]
    cv.stamp([row.replace("k", "K") for row in BELL_BODY], 5 + dx, 6)
    # Swinging clapper
    cx = [11, 10, 11, 12][i]
    cv.stamp(["KKK", "KyK", ".K."], cx, 15)
    # Top knob
    cv.stamp(["KK", "YK"], 11 + dx, 4)
    if i in (1, 3):
        cv.stamp(BELL_RING_L, 2, 8)
        cv.stamp(BELL_RING_R, 20, 8)
    return cv


def effort_spark(i: int) -> Canvas:
    cv = Canvas(SIZE, SIZE)
    # Pulsing golden gear/bulb core for deep-thinking effort steps (ADR-0056).
    gear_a: Grid = [
        "....KKKK....",
        "...KYYYYK...",
        ".KKYwwwwYKK.",
        "KYYwYYYYwYYK",
        "KYwYYwwYYwYK",
        "KYwYwwwwYwYK",
        "KYwYYwwYYwYK",
        "KYYwYYYYwYYK",
        ".KKYyyyyYKK.",
        "...KyyyyK...",
        "....KKKK....",
    ]
    gear_b: Grid = [
        ".KK......KK.",
        "KYYKKKKKKYYK",
        "KYYYwwwwYYYK",
        ".KYwYYYYwYK.",
        ".KYwYwwYwYK.",
        ".KYwYwwYwYK.",
        ".KYwYYYYwYK.",
        ".KYyyyyyyYK.",
        "KYYyKKKKyYYK",
        "KyyK....KyyK",
        ".KK......KK.",
    ]
    cv.stamp(gear_a if i % 2 == 0 else gear_b, 6, 6)
    rays = [
        [(11, 2), (12, 2), (11, 20), (12, 20), (2, 11), (21, 11)],
        [(4, 4), (19, 4), (4, 19), (19, 19)],
        [(11, 1), (12, 1), (11, 21), (12, 21), (1, 11), (22, 11)],
        [(3, 3), (20, 3), (3, 20), (20, 20)],
    ][i]
    for rx, ry in rays:
        cv.put(rx, ry, "w" if i == 2 else "Y")
    return cv


def memory(i: int) -> Canvas:
    cv = Canvas(SIZE, SIZE)
    cv.stamp(MEMORY_BOOK, 2, 4)
    # Ticking notes as memory is written/recalled.
    checks = [(8, 6), (8, 8), (8, 10)]
    for cx, cy in checks[: i % 4]:
        cv.put(cx, cy, "V")
        cv.put(cx + 1, cy, "V")
    if i in (1, 2):
        cv.stamp(["Y..", ".D.", "..D"], 16, 7 + i)
    return cv


def hourglass(i: int) -> Canvas:
    cv = Canvas(SIZE, SIZE)
    ox, oy = 5, 4
    cv.stamp(HOURGLASS_FRAME, ox, oy)
    if i == 0:
        cv.stamp(["YYYYYYYY"], ox + 3, oy + 3)
        cv.stamp(["YYYYYYYY"], ox + 3, oy + 4)
        cv.stamp(["YYYYYY"], ox + 4, oy + 5)
        cv.stamp(["YYYY"], ox + 5, oy + 6)
        cv.stamp(["yy"], ox + 6, oy + 11)
    elif i == 1:
        cv.stamp(["YYYYYYYY"], ox + 3, oy + 4)
        cv.stamp(["YYYYYY"], ox + 4, oy + 5)
        cv.stamp(["YYYY"], ox + 5, oy + 6)
        cv.put(ox + 6, oy + 7, "Y")
        cv.put(ox + 6, oy + 8, "Y")
        cv.stamp(["YYYY"], ox + 5, oy + 10)
        cv.stamp(["yyyyyy"], ox + 4, oy + 11)
    elif i == 2:
        cv.stamp(["YYYYYY"], ox + 4, oy + 5)
        cv.stamp(["YYYY"], ox + 5, oy + 6)
        cv.put(ox + 6, oy + 7, "Y")
        cv.put(ox + 6, oy + 8, "Y")
        cv.put(ox + 6, oy + 9, "Y")
        cv.stamp(["YYYYYY"], ox + 4, oy + 10)
        cv.stamp(["yyyyyyyy"], ox + 3, oy + 11)
    else:
        cv.stamp(["YYYY"], ox + 5, oy + 6)
        cv.stamp(["YYYY"], ox + 5, oy + 9)
        cv.stamp(["YYYYYYYY"], ox + 3, oy + 10)
        cv.stamp(["yyyyyyyy"], ox + 3, oy + 11)
    return cv


PROPS = {
    "searching": magnifier,
    "computer_use": computer,
    "file_management": documents,
    "mcp_connection": mcp_connection,
    "browser": browser,
    "cloud": cloud,
    "watch_bell": watch_bell,
    "effort_spark": effort_spark,
    "memory": memory,
    "hourglass": hourglass,
}
FRAMES_PER_PROP = 4
DURATION_MS = 250


def palette() -> dict[str, RGB]:
    return dict(PALETTE)
