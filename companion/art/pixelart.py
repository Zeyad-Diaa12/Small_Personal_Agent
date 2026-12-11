"""Small pixel-art toolkit: palette-keyed canvases, PNG encoding and Aseprite JSON.

Standard library only. Art is written as lists of strings, one character per pixel; each
character is a palette key and "." is transparent.
"""

from __future__ import annotations

import json
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

Grid = list[str]
RGB = tuple[int, int, int]
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def mirror(art: Grid) -> Grid:
    """Flip art horizontally."""
    return [row[::-1] for row in art]


@dataclass
class Canvas:
    """A width x height grid of palette keys (None = transparent)."""

    width: int
    height: int
    keys: list[str | None] = field(default_factory=list)
    clipped: list[tuple[int, int, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.keys:
            self.keys = [None] * (self.width * self.height)

    def put(self, x: int, y: int, key: str) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            self.keys[y * self.width + x] = key
        else:
            self.clipped.append((x, y, key))

    def get(self, x: int, y: int) -> str | None:
        return self.keys[y * self.width + x]

    def stamp(self, art: Grid, x0: int, y0: int, *, flip: bool = False) -> None:
        """Draw art with its top-left corner at (x0, y0). "." pixels are see-through.

        With flip=True the art is mirrored and placed at the mirrored position, so a stamp
        designed for the left side lands on the right side of the canvas.
        """
        if flip:
            w = max(len(r) for r in art)
            art = mirror([r.ljust(w, ".") for r in art])
            x0 = self.width - x0 - w
        for dy, row in enumerate(art):
            for dx, key in enumerate(row):
                if key != ".":
                    self.put(x0 + dx, y0 + dy, key)

    def shift_region(self, x0: int, y0: int, x1: int, y1: int, dy: int) -> None:
        """Move the pixels of a rectangle vertically by dy, clearing what is left behind."""
        rows = range(y0, y1 + 1)
        saved = {(x, y): self.get(x, y) for y in rows for x in range(x0, x1 + 1)}
        for x, y in saved:
            self.keys[y * self.width + x] = None
        for (x, y), key in saved.items():
            if key is not None:
                self.put(x, y + dy, key)


def check_palette(art: Grid, palette: dict[str, RGB], name: str) -> None:
    for y, row in enumerate(art):
        for x, key in enumerate(row):
            if key != "." and key not in palette:
                raise ValueError(f"{name}: unknown palette key {key!r} at ({x}, {y})")


def to_rgba(canvas: Canvas, palette: dict[str, RGB]) -> bytes:
    out = bytearray()
    for key in canvas.keys:
        if key is None:
            out += b"\x00\x00\x00\x00"
        else:
            out += bytes((*palette[key], 255))
    return bytes(out)


def blit_rgba(sheet: bytearray, sheet_w: int, tile: bytes, tile_w: int, x0: int, y0: int) -> None:
    tile_h = len(tile) // (tile_w * 4)
    for y in range(tile_h):
        src = tile[y * tile_w * 4 : (y + 1) * tile_w * 4]
        start = ((y0 + y) * sheet_w + x0) * 4
        sheet[start : start + tile_w * 4] = src


def scanlines(rgba: bytes, width: int) -> bytes:
    """Raw PNG image data: filter byte 0 before every row."""
    stride = width * 4
    rows = (rgba[i : i + stride] for i in range(0, len(rgba), stride))
    return b"".join(b"\x00" + row for row in rows)


def encode_png(rgba: bytes, width: int, height: int) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(scanlines(rgba, width), 9))
        + chunk(b"IEND", b"")
    )


def decode_png_raw(data: bytes) -> tuple[int, int, bytes]:
    """Return (width, height, raw scanlines) of a PNG written by encode_png.

    Used to compare pixels independently of the zlib build, whose compressed bytes may differ
    between platforms.
    """
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG file")
    pos, width, height, idat = len(PNG_SIGNATURE), 0, 0, b""
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        tag = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        if tag == b"IHDR":
            width, height = struct.unpack(">II", body[:8])
        elif tag == b"IDAT":
            idat += body
        pos += 12 + length
    return width, height, zlib.decompress(idat)


@dataclass
class Tag:
    name: str
    first: int
    last: int


def aseprite_json(
    image: str,
    cell: int,
    columns: int,
    sheet_size: tuple[int, int],
    frames: list[tuple[str, int, int]],
    tags: list[Tag],
    app: str,
) -> str:
    """Aseprite "array" export: frames (name, index, duration ms) laid out row by row.

    No timestamps or machine-specific data, so the output is deterministic.
    """
    out_frames = []
    for name, index, duration in frames:
        x, y = (index % columns) * cell, (index // columns) * cell
        out_frames.append(
            {
                "filename": name,
                "frame": {"x": x, "y": y, "w": cell, "h": cell},
                "rotated": False,
                "trimmed": False,
                "spriteSourceSize": {"x": 0, "y": 0, "w": cell, "h": cell},
                "sourceSize": {"w": cell, "h": cell},
                "duration": duration,
            }
        )
    doc = {
        "frames": out_frames,
        "meta": {
            "app": app,
            "version": "1",
            "image": image,
            "format": "RGBA8888",
            "size": {"w": sheet_size[0], "h": sheet_size[1]},
            "scale": "1",
            "frameTags": [
                {"name": t.name, "from": t.first, "to": t.last, "direction": "forward"}
                for t in tags
            ],
            "layers": [],
            "slices": [],
        },
    }
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def write_if_changed(path: Path, data: bytes) -> bool:
    """Write data unless the file already has exactly these bytes. Returns True on write."""
    if path.exists() and path.read_bytes() == data:
        return False
    path.write_bytes(data)
    return True
