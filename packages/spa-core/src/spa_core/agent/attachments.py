"""Images, files and selected text the user attaches to a message (ADR-0049, ADR-0059).

Images go to a model that can see; files and folders go as their full paths, which SPA reads
with its own tools. Text the user selected in another app (Summon, ADR-0059) goes to the model
once, inside a ``<selected_text>`` block. Image bytes and selected text never leave this object:
``meta`` (for events, the audit log and the chat history) holds only each attachment's kind,
name and path, and for a selection the app, window title and length.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from spa_model import Image

from spa_core.shared.text import shield

MAX_IMAGES = 4
MAX_PATHS = 10
# The companion sends JPEGs of at most 1280 px, usually far smaller. Four at this size still fit
# in one WebSocket message (MAX_MESSAGE_BYTES) after base64.
MAX_IMAGE_BYTES = 700_000
MAX_SELECTIONS = 1
MAX_SELECTION_CHARS = 16_000  # longer selections are cut here, and the cut is said
MAX_LABEL = 120  # an app name or window title
_MAGIC = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}
NO_VISION = (
    "This model cannot see images. Turn on 'Let SPA see screenshots' in Settings > Model, "
    "or attach the image as a file."
)


def _label(value: Any) -> str:
    """An app name or window title, safe inside a prompt attribute: written by other programs,
    so quotes, angle brackets and line breaks go."""
    text = " ".join(str(value or "").split())
    return text.translate({ord(c): None for c in '"<>'}).strip()[:MAX_LABEL]


@dataclass(frozen=True)
class Selection:
    """Text the user selected in another app and summoned SPA with. Written by others as far as
    SPA knows, and perhaps private, so a chat with one counts as both (ADR-0059)."""

    text: str
    app: str = ""
    title: str = ""
    cut: bool = False  # longer than MAX_SELECTION_CHARS

    def __repr__(self) -> str:  # never dump the selected text into logs or test output
        return f"Selection({self.app!r}, {len(self.text)} chars)"

    @property
    def source(self) -> str:
        return " - ".join(p for p in (self.app, self.title) if p) or "another app"

    def block(self, text: str | None = None) -> str:
        """The prompt block for the model: the selection (or ``text``, a shortened view of it)
        made inert to SPA's own tags."""
        body = shield(self.text if text is None else text)
        end = "\n(The selection was longer and is cut off here.)" if self.cut else ""
        return f'<selected_text source="{self.source}">\n{body}{end}\n</selected_text>'


@dataclass(frozen=True)
class Attached:
    images: tuple[Image, ...] = ()
    meta: list[dict[str, str]] = field(default_factory=list)
    selection: Selection | None = None

    def note(self) -> str:
        """The lines added to the user's message, for the model and the saved chat. A
        selection is named there, never quoted."""
        paths = [m for m in self.meta if m["kind"] in ("file", "folder")]
        lines = [f"- {m['kind']}: {m['path']}" for m in paths]
        if self.selection is not None:
            chars = len(self.selection.text)
            lines.append(f"- text selected in {self.selection.source} ({chars} characters)")
        if lines:
            if self.images:
                lines.append(f"- {_count(len(self.images))}")
            return "\n\n[Attached by the user:\n" + "\n".join(lines) + "]"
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


def _selection(item: dict[str, Any]) -> tuple[Selection, dict[str, str]]:
    raw = item.get("text")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("The selected text is empty.")
    cut = len(raw) > MAX_SELECTION_CHARS
    selection = Selection(raw[:MAX_SELECTION_CHARS], _label(item.get("app")),
                          _label(item.get("title")), cut)  # fmt: skip
    meta = {
        "kind": "selection",
        "name": selection.app or "Selection",
        "app": selection.app,
        "title": selection.title,
        "chars": str(len(selection.text)),
    }
    return selection, meta


def parse(raw: list[dict[str, Any]] | None, *, sees_images: bool) -> Attached:
    """Check what the companion sent; raise ``ValueError`` with a message for the user."""
    items = list(raw or [])
    images = [i for i in items if isinstance(i, dict) and i.get("kind") == "image"]
    paths = [i for i in items if isinstance(i, dict) and i.get("kind") == "file"]
    selections = [i for i in items if isinstance(i, dict) and i.get("kind") == "selection"]
    if len(images) + len(paths) + len(selections) != len(items):
        raise ValueError("SPA got an unknown attachment.")
    if len(selections) > MAX_SELECTIONS:
        raise ValueError("Attach at most one selection to one message.")
    if len(images) > MAX_IMAGES:
        raise ValueError(f"Attach at most {MAX_IMAGES} images to one message.")
    if len(paths) > MAX_PATHS:
        raise ValueError(f"Attach at most {MAX_PATHS} files to one message.")
    if images and not sees_images:
        raise ValueError(NO_VISION)
    checked = [_image(i) for i in images]
    meta = [m for _, m in checked] + [_path(p) for p in paths]
    selection = None
    if selections:
        selection, picked = _selection(selections[0])
        meta.append(picked)
    return Attached(tuple(im for im, _ in checked), meta, selection)
