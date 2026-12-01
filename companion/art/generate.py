"""Generate SPA companion sprite sheets, Aseprite JSON metadata and the dev preview page.

Deterministic, standard library only (ADR-0021 §5, ADR-0023). From the repository root:

    python companion/art/generate.py          # write the files
    python companion/art/generate.py --check  # exit 1 if the committed files are stale

Outputs:
    companion/assets/sprites/spa-companion.png + .json   10 core states, 48x48 frames
    companion/assets/sprites/spa-props.png + .json       4 props, 24x24 frames
    companion/dev/sprite-preview.html                    self-contained preview page
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

import character
import props
from pixelart import (
    Canvas,
    Tag,
    aseprite_json,
    blit_rgba,
    check_palette,
    decode_png_raw,
    encode_png,
    scanlines,
    to_rgba,
    write_if_changed,
)

ART = Path(__file__).resolve().parent
COMPANION = ART.parent
SPRITES = COMPANION / "assets" / "sprites"
PREVIEW = COMPANION / "dev" / "sprite-preview.html"
TEMPLATE = ART / "preview_template.html"
APP = "SPA sprite generator (companion/art/generate.py)"
COLUMNS = 8  # frames per sheet row; every state starts on a new row


class Sheet:
    """One exported sheet: PNG pixels plus Aseprite JSON."""

    def __init__(self, name: str, cell: int, rows: list[tuple[str, list[tuple[bytes, int]]]]):
        self.name = name
        self.cell = cell
        width, height = cell * COLUMNS, cell * len(rows)
        pixels = bytearray(width * height * 4)
        frames: list[tuple[str, int, int]] = []
        tags: list[Tag] = []
        for row, (tag, cells) in enumerate(rows):
            if len(cells) > COLUMNS:
                raise ValueError(f"{tag}: {len(cells)} frames, max {COLUMNS}")
            first = len(frames)
            for col, (rgba, duration) in enumerate(cells):
                blit_rgba(pixels, width, rgba, cell, col * cell, row * cell)
                # frame index in a COLUMNS-wide grid, so x/y in the JSON match the layout
                frames.append((f"{tag} {col}", row * COLUMNS + col, duration))
            tags.append(Tag(tag, first, len(frames) - 1))
        self.width, self.height = width, height
        self.rgba = bytes(pixels)
        self.png = encode_png(self.rgba, width, height)
        self.json = aseprite_json(
            f"{name}.png", cell, COLUMNS, (width, height), frames, tags, APP
        ).encode()

    @property
    def png_path(self) -> Path:
        return SPRITES / f"{self.name}.png"

    @property
    def json_path(self) -> Path:
        return SPRITES / f"{self.name}.json"


def character_sheet() -> Sheet:
    rows = []
    for state, make in character.STATES.items():
        cells = []
        for i, (pose, duration) in enumerate(make()):
            canvas, palette = character.build(pose)
            _check(canvas, palette, f"{state} {i}")
            cells.append((to_rgba(canvas, palette), duration))
        rows.append((state, cells))
    return Sheet("spa-companion", character.SIZE, rows)


def props_sheet() -> Sheet:
    palette = props.palette()
    rows = []
    for name, make in props.PROPS.items():
        cells = []
        for i in range(props.FRAMES_PER_PROP):
            canvas = make(i)
            _check(canvas, palette, f"{name} {i}")
            cells.append((to_rgba(canvas, palette), props.DURATION_MS))
        rows.append((name, cells))
    return Sheet("spa-props", props.SIZE, rows)


def _check(canvas: Canvas, palette: dict, name: str) -> None:
    keys = "".join(k for k in canvas.keys if k is not None)
    check_palette([keys], palette, name)


def preview_html(sheets: list[Sheet], pngs: dict[str, bytes]) -> bytes:
    """Fill the template with the sheets' JSON and the PNG bytes as data URIs."""
    data = {
        s.name: {
            "png": "data:image/png;base64," + base64.b64encode(pngs[s.name]).decode(),
            "sheet": json.loads(s.json),
        }
        for s in sheets
    }
    payload = json.dumps(data, separators=(",", ":"), sort_keys=True)
    template = TEMPLATE.read_text(encoding="utf-8")
    if "/*SPRITE_DATA*/null" not in template:
        raise ValueError("template is missing the /*SPRITE_DATA*/null placeholder")
    return template.replace("/*SPRITE_DATA*/null", payload).encode()


def check(sheets: list[Sheet]) -> list[str]:
    """Compare generated output with the files on disk. Returns a list of problems."""
    problems = []
    pngs = {}
    for s in sheets:
        if not s.png_path.exists():
            problems.append(f"missing {s.png_path.name}")
            continue
        data = s.png_path.read_bytes()
        pngs[s.name] = data
        w, h, raw = decode_png_raw(data)
        if (w, h) != (s.width, s.height) or raw != scanlines(s.rgba, s.width):
            problems.append(f"{s.png_path.name} pixels differ")
        if not s.json_path.exists() or s.json_path.read_bytes() != s.json:
            problems.append(f"{s.json_path.name} differs")
    if problems:
        return problems
    if not PREVIEW.exists() or PREVIEW.read_bytes() != preview_html(sheets, pngs):
        problems.append(f"{PREVIEW.name} differs")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate SPA companion sprite sheets.")
    parser.add_argument("--check", action="store_true", help="verify files are up to date")
    args = parser.parse_args()

    sheets = [character_sheet(), props_sheet()]
    if args.check:
        problems = check(sheets)
        for p in problems:
            print(f"stale: {p} (run python companion/art/generate.py)")
        return 1 if problems else 0

    SPRITES.mkdir(parents=True, exist_ok=True)
    PREVIEW.parent.mkdir(parents=True, exist_ok=True)
    pngs = {}
    for s in sheets:
        # keep existing PNG bytes when the pixels are unchanged (zlib output varies by build)
        if s.png_path.exists():
            w, h, raw = decode_png_raw(s.png_path.read_bytes())
            if (w, h) == (s.width, s.height) and raw == scanlines(s.rgba, s.width):
                pngs[s.name] = s.png_path.read_bytes()
        if s.name not in pngs:
            s.png_path.write_bytes(s.png)
            pngs[s.name] = s.png
        write_if_changed(s.json_path, s.json)
    write_if_changed(PREVIEW, preview_html(sheets, pngs))
    for s in sheets:
        print(f"{s.png_path.relative_to(COMPANION.parent)}  {s.width}x{s.height}")
    print(PREVIEW.relative_to(COMPANION.parent))
    return 0


if __name__ == "__main__":
    sys.exit(main())
