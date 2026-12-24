"""Big input, read in pieces (ADR-0037): text too big for one request is kept aside for the open
chat, and the model gets the first piece plus a note on how to read on with ``read_more``."""

from __future__ import annotations

import re
from collections import OrderedDict

from spa_core.agent.recall import STOP
from spa_core.tools.base import Tool, ToolFailed, object_schema, tool

_WORD = re.compile(r"\w+")

NAME = "read_more"
SHARE = 0.3  # a piece: this share of the room a request has next to the prompt and tools
MIN_PIECE = 2000
MAX_PIECE = 12_000
MAX_KEPT = 8
MAX_KEPT_CHARS = 4_000_000
GONE = (
    "Error: that text is no longer available (the chat changed or SPA restarted). Ask the user "
    "to share it again if you still need it."
)


def best_parts(text: str, query: str, width: int, skip: int) -> list[tuple[int, str]]:
    """Up to two non-overlapping parts of ``text`` (after ``skip``, which is shown anyway) of
    about ``width`` characters that hold the most distinct words of ``query``, with where
    each starts; at least two words must match."""
    words = {w for w in _WORD.findall(query.casefold()) if len(w) > 2 and w not in STOP}
    if not words or len(text) <= skip:
        return []
    step = max(50, width // 2)
    scored = []
    for at in range(skip, len(text), step):
        part = text[at : at + width]
        found = {w for w in _WORD.findall(part.casefold())} & words
        if len(found) >= 2:
            scored.append((len(found), at))
    picked: list[int] = []
    for _, at in sorted(scored, key=lambda x: (-x[0], x[1])):
        if all(abs(at - p) >= width for p in picked):
            picked.append(at)
        if len(picked) == 2:
            break
    parts = []
    for at in sorted(picked):  # whole lines: widen to a line break up to 200 characters away
        before = text.rfind("\n", max(skip, at - 200), at)
        start = before + 1 if before >= 0 else at
        stop = text.find("\n", at + width, at + width + 200)
        stop = len(text) if stop < 0 and at + width + 200 >= len(text) else stop
        stop = at + width if stop < 0 else stop
        parts.append((start, text[start:stop]))
    return parts


def piece_size(room_chars: int) -> int:
    """How many characters one piece may have, when a request has ``room_chars`` next to the
    system prompt and the tool definitions."""
    return max(MIN_PIECE, min(MAX_PIECE, int(room_chars * SHARE)))


class Pieces:
    """Texts kept aside for the open chat, by number. Dropped when the chat changes."""

    def __init__(self) -> None:
        self._texts: OrderedDict[int, str] = OrderedDict()
        self._next = 1

    def __bool__(self) -> bool:
        return bool(self._texts)

    def clear(self) -> None:
        self._texts.clear()

    def shorten(self, text: str, size: int, *, with_end: bool = False) -> str:
        """``text`` itself when it fits one piece, else its first piece and a note; the whole
        text is kept aside. ``with_end`` (a pasted message): the piece shows the start and the
        end, where a question about the pasted text usually is."""
        if len(text) <= size:
            return text
        ref = self._next
        self._next += 1
        self._texts[ref] = text
        while len(self._texts) > MAX_KEPT or (
            len(self._texts) > 1 and sum(len(t) for t in self._texts.values()) > MAX_KEPT_CHARS
        ):
            self._texts.popitem(last=False)
        if not with_end:
            return self._piece(ref, 0, size)
        end = size // 4
        tail = text[-end:]
        # The parts of the middle that share the most words with the end (the question), so
        # a small model gets the likely answer without having to look for it.
        # The end starts mid-word; that fragment ("872" of "1872") must not count as a word.
        query = tail.split(None, 1)[-1]
        found = best_parts(text[: len(text) - end], query, size // 8, skip=size // 2)
        first = size - end - sum(len(p) for _, p in found)
        shown = "".join(
            f"\n[Characters {at + 1:,}-{at + len(p):,} of text {ref}, which match your words:]\n{p}"
            for at, p in found
        )
        return (
            f"{text[:first]}\n[Text {ref}: {len(text):,} characters. Shown: the start "
            f"(1-{first:,}), the parts that match the end, and the end. Read on with "
            f"{NAME}(ref={ref}, start={first}), or jump to a word with {NAME}(ref={ref}, "
            f'find="...").]{shown}\n[The end of text {ref}:]\n{tail}'
        )

    def read(self, ref: int, start: int, size: int, find: str = "") -> str:
        if ref not in self._texts:
            raise ToolFailed(GONE)
        text = self._texts[ref]
        if not 0 <= start < len(text):
            raise ToolFailed(f"Error: text {ref} has {len(text)} characters.")
        if find.strip():
            at = text.casefold().find(find.strip().casefold(), start)
            if at < 0:
                return f"[Text {ref}: no {find.strip()!r} after character {start:,}.]"
            start = max(start, at - 200)
        return self._piece(ref, start, size)

    def _piece(self, ref: int, start: int, size: int) -> str:
        text = self._texts[ref]
        end = min(len(text), start + size)
        more = (
            f" Read on with {NAME}(ref={ref}, start={end})."
            if end < len(text)
            else " That is the end."
        )
        return (
            f"{text[start:end]}\n[Text {ref}: {len(text):,} characters; this is "
            f"{start + 1:,}-{end:,}.{more}]"
        )

    def tool(self, size: int) -> Tool:
        """``read_more``: the next piece of a text kept aside. Offered only while there is one."""
        return tool(
            NAME,
            "Read more of a long text that was cut short, as its note says: from start, or "
            "from the first place a word or phrase (find) appears.",
            object_schema(
                ["ref"],
                ref={"type": "integer", "minimum": 1},
                start={"type": "integer", "minimum": 0},
                find={"type": "string"},
            ),
            risk="read_only",
            run=lambda a: self.read(
                int(a["ref"]), int(a.get("start") or 0), size, str(a.get("find") or "")
            ),
            companion_state="thinking",
            repeats=True,
        )
