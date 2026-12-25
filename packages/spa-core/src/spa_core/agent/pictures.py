"""The pictures the model looked at, so the user can see them in the step (ADR-0081).

They stay in this program's memory: never on disk, in the activity log or in an event, which
carries only their ids. Old ones make room for new ones, a deleted chat takes its own along, and
all of them are gone when SPA closes.
"""

from __future__ import annotations

import secrets
import threading

from spa_model import Image

MAX_PICTURES = 24
MAX_BYTES = 24 * 1024 * 1024


class Pictures:
    def __init__(self, max_pictures: int = MAX_PICTURES, max_bytes: int = MAX_BYTES) -> None:
        self._max_pictures, self._max_bytes = max_pictures, max_bytes
        self._kept: dict[str, tuple[str | None, Image]] = {}  # the oldest first
        self._lock = threading.Lock()

    def keep(self, chat_id: str | None, images: tuple[Image, ...]) -> list[str]:
        """Keep what a step showed the model, and return an id for each picture."""
        ids = []
        with self._lock:
            for image in images:
                key = secrets.token_hex(8)
                self._kept[key] = (chat_id, image)
                ids.append(key)
            while len(self._kept) > self._max_pictures or self._bytes() > self._max_bytes:
                del self._kept[next(iter(self._kept))]
        return ids

    def get(self, key: str) -> Image | None:
        with self._lock:
            kept = self._kept.get(key)
        return kept[1] if kept else None

    def forget(self, chat_id: str) -> None:
        with self._lock:
            self._kept = {k: v for k, v in self._kept.items() if v[0] != chat_id}

    def clear(self) -> None:
        with self._lock:
            self._kept.clear()

    def _bytes(self) -> int:
        return sum(len(image.data) for _, image in self._kept.values())
