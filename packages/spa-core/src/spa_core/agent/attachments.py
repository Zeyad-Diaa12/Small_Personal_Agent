"""Images and files the user attaches to a message (ADR-0049).

Images go to a model that can see; files and folders go as their full paths, which SPA reads
with its own tools. Image bytes never leave this object: ``meta`` (for events, the audit log and
the chat history) holds only each attachment's kind, name and path.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from spa_model import Image

MAX_IMAGES = 4
MAX_PATHS = 10
# The companion sends JPEGs of at most 1280 px, usually far smaller. Four at this size still fit
# in one WebSocket message (MAX_MESSAGE_BYTES) after base64.
MAX_IMAGE_BYTES = 700_000
_MAGIC = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}
NO_VISION = (
    "This model cannot see images. Turn on 'Let SPA see screenshots' in Settings > Model, "
    "or attach the image as a file."
)


@dataclass(frozen=True)
class Attached:
    images: tuple[Image, ...] = ()
    meta: list[dict[str, str]] = field(default_factory=list)

    def note(self) -> str:
        """The lines added to the user's message, for the model and the saved chat."""
        paths = [m for m in self.meta if m["kind"] != "image"]
        if paths:
            lines = "\n".join(f"- {m['kind']}: {m['path']}" for m in paths)
            note = f"\n\n[Attached by the user:\n{lines}"
            if self.images:
                note += f"\n- {_count(len(self.images))}"
            return note + "]"
        if self.images:
            return f"\n\n[Attached: {_count(len(self.images))}]"
        return ""


def _count(n: int) -> str:
    return "1 image" if n == 1 else f"{n} images"


def _image(item: dict[str, Any]) -> tuple[Image, dict[str, str]]:
    mime = str(item.get("mime", ""))
    if mime not in _MAGIC:
        raise ValueError("An attached image must be PNG or JPEG.")
    try:
        data = base64.b64decode(str(item.get("data", "")), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("An attached image is not a valid image.") from None
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("An attached image is too big.")
    if not data.startswith(_MAGIC[mime]):
        raise ValueError("An attached image is not a valid image.")
    name = str(item.get("name") or "Image")[:120]
    return Image(mime, data), {"kind": "image", "name": name}


def _path(item: dict[str, Any]) -> dict[str, str]:
    raw = str(item.get("path", ""))
    path = Path(raw)
    if not raw or not path.is_absolute():
        raise ValueError("An attached file needs its full path.")
    if not path.exists():
        raise ValueError(f"The attached file was not found: {raw}")
    kind = "folder" if path.is_dir() else "file"
    return {"kind": kind, "name": path.name or raw, "path": str(path)}


def parse(raw: list[dict[str, Any]] | None, *, sees_images: bool) -> Attached:
    """Check what the companion sent; raise ``ValueError`` with a message for the user."""
    items = list(raw or [])
    images = [i for i in items if isinstance(i, dict) and i.get("kind") == "image"]
    paths = [i for i in items if isinstance(i, dict) and i.get("kind") == "file"]
    if len(images) + len(paths) != len(items):
        raise ValueError("SPA got an unknown attachment.")
    if len(images) > MAX_IMAGES:
        raise ValueError(f"Attach at most {MAX_IMAGES} images to one message.")
    if len(paths) > MAX_PATHS:
        raise ValueError(f"Attach at most {MAX_PATHS} files to one message.")
    if images and not sees_images:
        raise ValueError(NO_VISION)
    checked = [_image(i) for i in images]
    meta = [m for _, m in checked] + [_path(p) for p in paths]
    return Attached(tuple(im for im, _ in checked), meta)
