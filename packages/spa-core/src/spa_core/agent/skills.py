"""What the agent knows about the user's skills (ADR-0032): the list in the system prompt, and
``/skill-name`` typed by the user (the controller then loads that skill with use_skill).

The list holds each turned-on skill's name and a clipped description. It sits at the end of
the system prompt, where a change (the user turning a skill on or off) costs little: the server
reads again only what follows it (ADR-0028 note). Of a skill someone else wrote, the model reads
only the name until the user trusts its files (ADR-0079).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping

from spa_core.shared.text import shield
from spa_core.storage.skills import Skill, SkillStore, trusted

MAX_LISTED = 30
DESCRIPTION_CHARS = 200
CATALOG_CHARS = 6000  # about 1,500 tokens
_COMMAND = re.compile(r"/([a-z0-9]+(?:-[a-z0-9]+)*)(?:\s+|$)")
UNCHECKED = "(imported, not checked yet)"


def described(skill: Skill, marks: Mapping[str, str]) -> str:
    """What the model may read about a skill: an unchecked one's words are someone else's."""
    if not trusted(skill, marks):
        return UNCHECKED
    text = " ".join(shield(skill.description).split())
    if len(text) > DESCRIPTION_CHARS:
        text = text[: DESCRIPTION_CHARS - 1].rstrip() + "…"
    return text


def listed_skills(
    skills: list[Skill], on: set[str], marks: Mapping[str, str]
) -> tuple[list[tuple[str, str]], int]:
    """(name, description) of the turned-on skills within the size caps, in order, and how many
    turned-on skills are left out."""
    turned_on = [k for k in skills if k.name in on]
    out: list[tuple[str, str]] = []
    used = 0
    for skill in turned_on:
        text = described(skill, marks)
        used += len(skill.name) + len(text) + 4
        if len(out) >= MAX_LISTED or used > CATALOG_CHARS:
            break
        out.append((skill.name, text))
    return out, len(turned_on) - len(out)


class SkillBook:
    def __init__(
        self,
        store: SkillStore,
        enabled: Callable[[], list[str]],
        marks: Callable[[], Mapping[str, str]] = dict,
    ) -> None:
        self._store = store
        self._enabled = enabled
        self._marks = marks

    def listing(self) -> tuple[list[tuple[str, str]], int]:
        """The list for the system prompt, and how many turned-on skills it leaves out."""
        return listed_skills(self._store.list(), set(self._enabled()), self._marks())

    def catalog(self) -> list[tuple[str, str]]:
        return self.listing()[0]

    def started(self, text: str) -> str | None:
        """The turned-on skill a message starts with as ``/name``, or None."""
        m = _COMMAND.match(text)
        if not m or m.group(1) not in self._enabled() or self._store.get(m.group(1)) is None:
            return None
        return m.group(1)
