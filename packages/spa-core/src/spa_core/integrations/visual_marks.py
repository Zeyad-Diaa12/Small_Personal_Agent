"""Transient screenshot labels. No resizing, disk, callbacks into the target or new hit areas."""

from __future__ import annotations

import ctypes as c
import sys
import uuid
from contextlib import ExitStack

from spa_model import Image

# A small bitmap font keeps marks consistent across machines and font settings.
_DIGITS = ("75557", "26227", "71747", "71717", "55711", "74717", "74757", "71111", "75757", "75717")
_MAX_BYTES = 12 * 1024 * 1024
Mark = tuple[int, int, int]  # stable number, screenshot x and y of a control's top left


def annotate(image: Image, marks: list[Mark], *, logical_ratio: float = 1.0) -> Image:
    """Return the unmodified image on unsupported hosts, formats or codec failures."""
    if sys.platform != "win32" or not marks or not 0 < len(image.data) <= _MAX_BYTES:
        return image
    if image.mime not in ("image/png", "image/jpeg"):
        return image
    try:
        with ExitStack() as stack:
            return _render(stack, image, marks, logical_ratio)
    except (OSError, ValueError, OverflowError, c.ArgumentError):
        return image


def _render(stack: ExitStack, image: Image, marks: list[Mark], logical_ratio: float) -> Image:
    if sys.platform != "win32":
        return image
    # GDI+ decodes only local browser and managed driver captures. Use an in-memory
    # COM stream for both directions and keep it alive for the lifetime of the bitmap.
    gdip = c.WinDLL("gdiplus")
    stream = c.WinDLL("shlwapi").SHCreateMemStream
    stream.restype = c.c_void_p
    stream.argtypes = [c.c_char_p, c.c_uint]
    ptr, ref = c.c_void_p, c.byref

    def check(status: int) -> None:
        if status:
            raise ValueError("image codec unavailable")

    def make_stream(data: bytes) -> c.c_void_p:
        handle = ptr(stream(data, len(data)))
        if not handle:
            raise ValueError("no memory stream")
        stack.callback(c.WINFUNCTYPE(c.c_ulong)(2, "Release"), handle)
        return handle

    class Startup(c.Structure):
        _fields_ = [
            ("version", c.c_uint),
            ("callback", ptr),
            ("thread", c.c_int),
            ("codecs", c.c_int),
        ]

    token = ptr()
    check(gdip.GdiplusStartup(ref(token), ref(Startup(1, None, 0, 1)), None))
    stack.callback(gdip.GdiplusShutdown, token)
    source = make_stream(image.data)
    bitmap, graphics, dark, light = ptr(), ptr(), ptr(), ptr()
    check(gdip.GdipLoadImageFromStream(source, ref(bitmap)))
    stack.callback(gdip.GdipDisposeImage, bitmap)
    width, height = c.c_uint(), c.c_uint()
    check(gdip.GdipGetImageWidth(bitmap, ref(width)))
    check(gdip.GdipGetImageHeight(bitmap, ref(height)))
    if width.value * height.value > 4_194_304:
        return image
    # Some non-DPI-aware apps paint at logical size into the top-left of a
    # physical-size bitmap. Only compensate when both padding strips exist.
    if 0.2 <= logical_ratio < 0.98:

        def black(x: int, y: int) -> bool:
            pixel = c.c_uint()
            check(gdip.GdipBitmapGetPixel(bitmap, x, y, ref(pixel)))
            return pixel.value & 0xFFFFFF == 0

        w, h = width.value, height.value
        if all(
            black(w - 2, y) and black(x, h - 2)
            for x, y in ((w * i // 10, h * i // 10) for i in range(1, 10))
        ):
            marks = [(n, round(x * logical_ratio), round(y * logical_ratio)) for n, x, y in marks]
    check(gdip.GdipGetImageGraphicsContext(bitmap, ref(graphics)))
    with ExitStack() as painting:
        painting.callback(gdip.GdipDeleteGraphics, graphics)
        for brush, color in ((dark, 0xFF161B36), (light, 0xFFFFDC54)):
            check(gdip.GdipCreateSolidFill(c.c_uint(color), ref(brush)))
            painting.callback(gdip.GdipDeleteBrush, brush)
        boxes: list[tuple[int, int, int]] = []
        for number, x, y in marks[:160]:
            if number < 0 or not (0 <= x < width.value and 0 <= y < height.value):
                continue
            label = str(number)
            w = 8 * len(label) + 4
            x, y = min(x, width.value - w), max(0, y - 15)
            if x < 0 or y + 14 > height.value:
                continue
            if any(abs(y - t) < 15 and x < r and x + w > left for left, t, r in boxes):
                continue
            boxes.append((x, y, x + w))
            check(gdip.GdipFillRectangleI(graphics, dark, x, y, w, 14))
            for i, digit in enumerate(label):
                for j, bits in enumerate(_DIGITS[int(digit)]):
                    for k in range(3):
                        if int(bits) & (4 >> k):
                            check(
                                gdip.GdipFillRectangleI(
                                    graphics, light, x + 3 + 8 * i + 2 * k, y + 2 + 2 * j, 2, 2
                                )
                            )
            if len(boxes) >= 32:
                break
    if not boxes:
        return image
    output = make_stream(b"")
    png = c.create_string_buffer(uuid.UUID("557cf406-1a04-11d3-9a73-0000f81ef32e").bytes_le)
    check(gdip.GdipSaveImageToStream(bitmap, output, png, None))
    seek = c.WINFUNCTYPE(c.c_long, c.c_longlong, c.c_uint, ptr)(5, "Seek")
    read = c.WINFUNCTYPE(c.c_long, ptr, c.c_ulong, ptr)(3, "Read")
    length = c.c_ulonglong()
    check(seek(output, 0, 2, ref(length)))
    if not 0 < length.value <= _MAX_BYTES:
        return image
    check(seek(output, 0, 0, None))
    buf, got = c.create_string_buffer(length.value), c.c_ulong()
    check(read(output, buf, length.value, ref(got)))
    return Image("image/png", buf.raw) if got.value == length.value else image
