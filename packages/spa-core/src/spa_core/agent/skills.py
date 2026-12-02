"""What the agent knows about the user's skills (ADR-0032): the list in the system prompt, and
``/skill-name`` typed by the user (the controller then loads that skill with use_skill).

The list holds each turned-on skill's name and a clipped description. It sits at the end of
the system prompt, where a change (the user turning a skill on or off) costs little: the server
reads again only what follows it (ADR-0028 note).
"""

from __future__ import annotations

import re
from collections.abc import Callable

from spa_core.storage.skills import SkillStore

MAX_LISTED = 30
DESCRIPTION_CHARS = 200
CATALOG_CHARS = 6000  # about 1,500 tokens
_COMMAND = re.compile(r"/([a-z0-9]+(?:-[a-z0-9]+)*)(?:\s+|$)")


class SkillBook:
    def __init__(self, store: SkillStore, enabled: Callable[[], list[str]]) -> None:
        self._store = store
        self._enabled = enabled

    def catalog(self) -> list[tuple[str, str]]:
        """(name, description) of the turned-on skills, within the size caps."""
        on = set(self._enabled())
        out: list[tuple[str, str]] = []
        used = 0
        for skill in self._store.list():
            if skill.name not in on:
                continue
            text = " ".join(skill.description.split())
            if len(text) > DESCRIPTION_CHARS:
                text = text[: DESCRIPTION_CHARS - 1].rstrip() + "…"
            used += len(skill.name) + len(text) + 4
            if len(out) >= MAX_LISTED or used > CATALOG_CHARS:
                break
            out.append((skill.name, text))
        return out

    def started(self, text: str) -> str | None:
        """The turned-on skill a message starts with as ``/name``, or None."""
        m = _COMMAND.match(text)
        if not m or m.group(1) not in self._enabled() or self._store.get(m.group(1)) is None:
            return None
        return m.group(1)
