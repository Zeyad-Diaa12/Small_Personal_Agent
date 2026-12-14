"""Generate SPA companion sprite sheets, Aseprite JSON metadata and the dev preview page.

Deterministic, standard library only (ADR-0021 §5, ADR-0023). From the repository root:

    python companion/art/generate.py          # write the files
    python companion/art/generate.py --check  # exit 1 if the committed files are stale

Outputs:
    companion/assets/sprites/spa-companion.png + .json   every state in the default look, 48x48
    companion/assets/sprites/spa-props.png + .json       4 props, 24x24 frames
    companion/assets/sprites/spa-appearance.json         colour slots, palette, variant names
    companion/assets/sprites/look/spa-body-*.png         indexed body sheets, one per
                                                         hairstyle x outfit style
    companion/assets/sprites/look/spa-layer-*.png        indexed face and accessory layers
    companion/dev/sprite-preview.html                    self-contained preview page

Indexed sheets store a palette key per pixel (red channel = position in the appearance's
``keys``, alpha 0 = transparent); the companion paints them with the user's colours. They all
share the frame layout of ``spa-companion.json``.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from dataclasses import replace
from pathlib import Path

import character
import props
from character import accessories, bed, face, parts
from character.hair import HEADS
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
LOOK = SPRITES / "look"
APPEARANCE = SPRITES / "spa-appearance.json"
PREVIEW = COMPANION / "dev" / "sprite-preview.html"
TEMPLATE = ART / "preview_template.html"
APP = "SPA sprite generator (companion/art/generate.py)"
COLUMNS = 8  # frames per sheet row; every state starts on a new row


class Sheet:
    """One exported sheet: PNG pixels plus Aseprite JSON."""

    def __init__(
        self,
        name: str,
        cell: int,
        rows: list[tuple[str, list[tuple[bytes, int]]]],
        *,
        folder: Path = SPRITES,
        with_json: bool = True,
    ):
        self.name = name
        self.folder = folder
        self.with_json = with_json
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
        return self.folder / f"{self.name}.png"

    @property
    def json_path(self) -> Path:
        return self.folder / f"{self.name}.json"


KEYS = list(character.PALETTE)  # an indexed pixel's red channel is its key's position here
INDEX = {k: (i, 0, 0) for i, k in enumerate(KEYS)}


def _over(canvas: Canvas, layer: Canvas) -> Canvas:
    canvas.keys = [k if k is not None else b for k, b in zip(layer.keys, canvas.keys, strict=True)]
    return canvas


BED_BACK = [
    *(bed.BED_LAYERS[s] for s in bed.BED_STYLES),
    *(bed.DECOR_LAYERS[d] for d in bed.DECOR_BACK),
]
BED_FRONT = [
    *bed.QUILT_LAYERS.values(),
    *(bed.DECOR_LAYERS[d] for d in bed.BED_DECOR if d not in bed.DECOR_BACK),
    *bed.EFFECT_LAYERS.values(),
]


def character_sheet() -> Sheet:
    """Every state in the default look (the preview, and the companion's fast path): the
    default headboard behind the default body, then the default face layer (blush) and the
    default quilt pattern."""
    headboard = bed.BED_LAYERS[bed.BED_STYLES[0]]
    pattern = bed.QUILT_LAYERS[bed.QUILT_PATTERNS[0]]
    rows = []
    for state, make in character.STATES.items():
        cells = []
        for i, (pose, duration) in enumerate(make()):
            drawn = bed.layers(pose)
            canvas = _over(drawn[headboard], character.build(pose))
            canvas = _over(_over(canvas, face.layers(pose)["blush"]), drawn[pattern])
            _check(canvas, character.PALETTE, f"{state} {i}")
            cells.append((to_rgba(canvas, character.PALETTE), duration))
        rows.append((state, cells))
    return Sheet("spa-companion", character.SIZE, rows)


def body_sheets() -> list[Sheet]:
    """One indexed sheet per hairstyle and outfit style."""
    sheets = []
    for hair in character.HAIRSTYLES:
        for style in character.OUTFIT_STYLES:
            rows = []
            for state, make in character.STATES.items():
                cells = []
                for i, (pose, duration) in enumerate(make()):
                    canvas = character.build(replace(pose, hair=hair, style=style))
                    _check(canvas, character.PALETTE, f"{hair} {style} {state} {i}")
                    cells.append((to_rgba(canvas, INDEX), duration))
                rows.append((state, cells))
            sheets.append(
                Sheet(
                    f"spa-body-{hair}-{style}", character.SIZE, rows, folder=LOOK, with_json=False
                )
            )
    return sheets


def layer_sheets() -> list[Sheet]:
    """One indexed sheet per face and accessory layer, frame for frame with the body sheets."""
    names = [*BED_BACK, *accessories.BACK, *accessories.FRONT, *face.LAYERS, *BED_FRONT]
    rows: dict[str, list[tuple[str, list[tuple[bytes, int]]]]] = {n: [] for n in names}
    for state, make in character.STATES.items():
        cells: dict[str, list[tuple[bytes, int]]] = {n: [] for n in names}
        for i, (pose, duration) in enumerate(make()):
            drawn = accessories.layers(pose) | face.layers(pose) | bed.layers(pose)
            for n in names:
                _check(drawn[n], character.PALETTE, f"{n} {state} {i}")
                cells[n].append((to_rgba(drawn[n], INDEX), duration))
        for n in names:
            rows[n].append((state, cells[n]))
    return [
        Sheet(f"spa-layer-{n.replace('_', '-')}", character.SIZE, rows[n], folder=LOOK,
              with_json=False)
        for n in names
    ]  # fmt: skip


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def appearance_json() -> bytes:
    """What the companion needs to paint the indexed sheets and offer the choices."""
    data = {
        "version": 2,
        "frames": "spa-companion.json",
        "keys": "".join(KEYS),
        "palette": {k: _hex(rgb) for k, rgb in character.PALETTE.items()},
        "slots": character.SLOTS,
        "defaults": {
            slot: _hex(character.PALETTE[roles["base"][0]])
            for slot, roles in character.SLOTS.items()
        },
        "colors": ["skin", "hair", "eyes", "outfit", "trim", "pants", "shoes"],
        "hairstyles": character.HAIRSTYLES,
        "outfit_styles": character.OUTFIT_STYLES,
        "eye_shapes": face.EYE_SHAPES,
        "brows": face.BROWS,
        # brow style -> the hairstyles whose fringe hides it
        "brows_hidden": {
            style: [h for h in character.HAIRSTYLES if not face.brow_shows(h, style)]
            for style in face.BROWS[1:]
        },
        "accessories": accessories.ACCESSORIES,
        "indicators": accessories.INDICATORS,
        "exclusive": accessories.EXCLUSIVE,
        # the bed (ADR-0021 note, 2026-12-06): a headboard, a quilt pattern and four colours
        "bed_styles": bed.BED_STYLES,
        "quilt_patterns": bed.QUILT_PATTERNS,
        "bed_decor": bed.BED_DECOR,
        "bed_effects": bed.BED_EFFECTS,
        "bed_colors": character.BED_SLOTS,
        "body": "look/spa-body-{hairstyle}-{outfit_style}.png",
        "layers": {
            "back": [*BED_BACK, *accessories.BACK],
            "front": [*face.LAYERS, *accessories.FRONT, *BED_FRONT],
            "of": accessories.LAYERS,
            "bed": bed.BED_LAYERS,
            "quilt": bed.QUILT_LAYERS,
            "decor": bed.DECOR_LAYERS,
            "effect": bed.EFFECT_LAYERS,
            "file": "look/spa-layer-{layer}.png",
        },
    }
    return (json.dumps(data, indent=2) + "\n").encode()


MIN_DURATION_MS = 60
MAX_DURATION_MS = 2000


def validate_states() -> None:
    """Validate every state and prop: strictly within 48x48 (24x24 for props), frame 0
    non-empty (reduced-motion safe, ADR-0021), and frame durations within 60-2000 ms."""
    for state, make in character.STATES.items():
        frames = make()
        if not frames:
            raise ValueError(f"state {state}: has no frames")
        if len(frames) > COLUMNS:
            raise ValueError(f"state {state}: {len(frames)} frames, max {COLUMNS}")
        for i, (pose, duration) in enumerate(frames):
            if not (MIN_DURATION_MS <= duration <= MAX_DURATION_MS):
                raise ValueError(
                    f"state {state} frame {i}: duration {duration}ms outside "
                    f"[{MIN_DURATION_MS}, {MAX_DURATION_MS}]"
                )
            canvas = character.build(pose)
            if (canvas.width, canvas.height) != (character.SIZE, character.SIZE):
                raise ValueError(
                    f"state {state} frame {i}: size {canvas.width}x{canvas.height} != "
                    f"{character.SIZE}x{character.SIZE}"
                )
            if canvas.clipped:
                x, y, key = canvas.clipped[0]
                raise ValueError(
                    f"state {state} frame {i}: pixel {key!r} at ({x}, {y}) outside "
                    f"{character.SIZE}x{character.SIZE}"
                )
            if i == 0 and not any(k is not None for k in canvas.keys):
                raise ValueError(f"state {state}: frame 0 is empty (invalid for reduced motion)")
            for layer_name, layer_cv in (
                accessories.layers(pose) | face.layers(pose) | bed.layers(pose)
            ).items():
                if layer_cv.clipped:
                    x, y, key = layer_cv.clipped[0]
                    raise ValueError(
                        f"state {state} frame {i} layer {layer_name}: pixel {key!r} at "
                        f"({x}, {y}) outside {character.SIZE}x{character.SIZE}"
                    )

    if not (MIN_DURATION_MS <= props.DURATION_MS <= MAX_DURATION_MS):
        raise ValueError(
            f"props duration {props.DURATION_MS}ms outside [{MIN_DURATION_MS}, {MAX_DURATION_MS}]"
        )
    for name, make in props.PROPS.items():
        for i in range(props.FRAMES_PER_PROP):
            canvas = make(i)
            if (canvas.width, canvas.height) != (props.SIZE, props.SIZE):
                raise ValueError(
                    f"prop {name} frame {i}: size {canvas.width}x{canvas.height} != "
                    f"{props.SIZE}x{props.SIZE}"
                )
            if canvas.clipped:
                x, y, key = canvas.clipped[0]
                raise ValueError(
                    f"prop {name} frame {i}: pixel {key!r} at ({x}, {y}) outside "
                    f"{props.SIZE}x{props.SIZE}"
                )
            if i == 0 and not any(k is not None for k in canvas.keys):
                raise ValueError(f"prop {name}: frame 0 is empty (invalid for reduced motion)")


def validate_looks() -> None:
    """Rules the variants rely on: one shared face, a hat that fits every hairstyle, and at
    most 256 palette keys (one byte per indexed pixel)."""
    if len(KEYS) > 256:
        raise ValueError(f"{len(KEYS)} palette keys; indexed sheets hold at most 256")
    base = parts.HEAD
    crown = range(0, accessories.HAT_ROWS - 2)  # above the brim
    for name, head in HEADS.items():
        if len(head) != len(base) or any(len(r) != len(base[0]) for r in head):
            raise ValueError(f"hairstyle {name}: the head must be {len(base[0])}x{len(base)}")
        for y in parts.FACE_ROWS:
            if (
                head[y][parts.FACE_COLS.start : parts.FACE_COLS.stop]
                != base[y][parts.FACE_COLS.start : parts.FACE_COLS.stop]
            ):
                raise ValueError(f"hairstyle {name}: face row {y} differs from the others")
        for y in crown:
            for x, key in enumerate(head[y]):
                hat = accessories.HAT[y][x] if x < len(accessories.HAT[y]) else "."
                if key != "." and hat == ".":
                    raise ValueError(f"hairstyle {name}: hair at ({x}, {y}) shows through the hat")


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


def _stale(looks: list[Sheet]) -> list[Path]:
    """Look sheets on disk that the generator no longer writes."""
    wanted = {s.png_path.name for s in looks}
    return sorted(p for p in LOOK.glob("*.png") if p.name not in wanted)


def check(preview: list[Sheet], looks: list[Sheet]) -> list[str]:
    """Compare generated output with the files on disk. Returns a list of problems."""
    problems = [f"unused {p.name}" for p in _stale(looks)]
    pngs = {}
    for s in preview + looks:
        if not s.png_path.exists():
            problems.append(f"missing {s.png_path.name}")
            continue
        data = s.png_path.read_bytes()
        pngs[s.name] = data
        w, h, raw = decode_png_raw(data)
        if (w, h) != (s.width, s.height) or raw != scanlines(s.rgba, s.width):
            problems.append(f"{s.png_path.name} pixels differ")
        if s.with_json and (not s.json_path.exists() or s.json_path.read_bytes() != s.json):
            problems.append(f"{s.json_path.name} differs")
    if not APPEARANCE.exists() or APPEARANCE.read_bytes() != appearance_json():
        problems.append(f"{APPEARANCE.name} differs")
    if problems:
        return problems
    if not PREVIEW.exists() or PREVIEW.read_bytes() != preview_html(preview, pngs):
        problems.append(f"{PREVIEW.name} differs")
    return problems


def write(s: Sheet, pngs: dict[str, bytes]) -> None:
    """Write one sheet, keeping the PNG bytes when the pixels are unchanged (zlib output
    varies by build)."""
    s.folder.mkdir(parents=True, exist_ok=True)
    if s.png_path.exists():
        w, h, raw = decode_png_raw(s.png_path.read_bytes())
        if (w, h) == (s.width, s.height) and raw == scanlines(s.rgba, s.width):
            pngs[s.name] = s.png_path.read_bytes()
    if s.name not in pngs:
        s.png_path.write_bytes(s.png)
        pngs[s.name] = s.png
    if s.with_json:
        write_if_changed(s.json_path, s.json)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate SPA companion sprite sheets.")
    parser.add_argument("--check", action="store_true", help="verify files are up to date")
    args = parser.parse_args()

    validate_looks()
    validate_states()
    preview = [character_sheet(), props_sheet()]
    looks = body_sheets() + layer_sheets()
    if args.check:
        problems = check(preview, looks)
        for p in problems:
            print(f"stale: {p} (run python companion/art/generate.py)")
        return 1 if problems else 0

    PREVIEW.parent.mkdir(parents=True, exist_ok=True)
    pngs: dict[str, bytes] = {}
    for old in _stale(looks):
        old.unlink()
    for s in preview + looks:
        write(s, pngs)
    write_if_changed(APPEARANCE, appearance_json())
    write_if_changed(PREVIEW, preview_html(preview, pngs))
    for s in preview:
        print(f"{s.png_path.relative_to(COMPANION.parent)}  {s.width}x{s.height}")
    print(f"{len(looks)} look sheets in {LOOK.relative_to(COMPANION.parent)}")
    print(APPEARANCE.relative_to(COMPANION.parent))
    print(PREVIEW.relative_to(COMPANION.parent))
    return 0


if __name__ == "__main__":
    sys.exit(main())
